import argparse
import numpy as np
from gift_creator import GIFTCreator

# Timeline in seconds.
T_WAKE = 10.0
T_POSSESS = 28.0
T_SILENCE = 40.0
T_EYE_OPEN = 41.0
T_EYE_RAGE = 50.0
T_STRIKE = 51.5
T_BLACKOUT = 51.9
T_EMBERS_RETURN = 53.5
T_END = 60.0

SLOW_BEAT_HZ = 0.5
FAST_BEAT_HZ = 2.6
EMBER_HEIGHT = 0.14
EYE_HEIGHT = 0.45
EYE_HALF_WIDTH = 1.4
EYE_LID = 0.10

BLACK = np.array([0.0, 0.0, 0.0])
BLOOD = np.array([120.0, 0.0, 0.0])
RED = np.array([255.0, 0.0, 0.0])
EMBER = np.array([255.0, 70.0, 0.0])
EYE_IRIS = np.array([255.0, 140.0, 0.0])
EYE_CORE = np.array([255.0, 220.0, 60.0])
STRIKE = np.array([230.0, 200.0, 255.0])

# (time, gaze offset in radians) for the scanning eye.
GAZE_KEYS = np.array([
    (41.0, 0.0), (43.0, 0.0), (44.6, 1.1), (45.8, 1.1),
    (47.2, -1.0), (48.4, -1.0), (49.6, 0.0), (51.5, 0.0),
])
BLINKS = (44.0, 48.9)


def smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def fire_ramp(heat):
    """Map heat 0..1 to black -> blood -> red -> ember."""
    stops = np.array([0.0, 0.35, 0.75, 1.0])
    colors = np.stack([BLACK, BLOOD, RED, EMBER])
    return np.stack([np.interp(heat, stops, colors[:, c]) for c in range(3)], axis=1)


def beat_frequency(t):
    if t < T_WAKE or t >= T_SILENCE:
        return 0.0
    if t < T_POSSESS:
        return SLOW_BEAT_HZ
    ramp = (t - T_POSSESS) / (T_SILENCE - T_POSSESS)
    return SLOW_BEAT_HZ + (FAST_BEAT_HZ - SLOW_BEAT_HZ) * ramp ** 1.5


def lub_dub(frac):
    lub = np.exp(-((frac - 0.08) / 0.05) ** 2)
    dub = 0.65 * np.exp(-((frac - 0.32) / 0.07) ** 2)
    return min(1.0, lub + dub)


def create_pure_evil(position_map_path, output_path, fps=30, eye_angle_deg=45.0):
    creator = GIFTCreator(framerate=fps)
    creator.load_position_map(position_map_path)
    n = creator.led_count

    pos = creator.get_positions_array()
    z = pos[:, 2]
    z_norm = (z - z.min()) / max(z.max() - z.min(), 1e-9)
    angle = np.arctan2(pos[:, 1], pos[:, 0])
    eye_angle = np.radians(eye_angle_deg)

    rng = np.random.default_rng(666)
    led_phase = rng.uniform(0, 2 * np.pi, n)
    ember_cycles = rng.integers(8, 20, n)
    in_embers = z_norm < EMBER_HEIGHT
    spark = np.zeros(n)

    slow_beats = (T_POSSESS - T_WAKE) * SLOW_BEAT_HZ
    total_frames = int(fps * T_END)
    beat_phase = 0.0
    print(f"Generating Pure Evil: {T_END:.0f}s, {total_frames} frames...")

    for frame in range(total_frames):
        t = frame / fps
        rgb = np.zeros((n, 3))

        # Embers breathing at the base of the dead tree.
        ember_gain = 1.0
        if T_SILENCE <= t < T_EMBERS_RETURN:
            ember_gain = 0.0
        elif t >= T_EMBERS_RETURN:
            ember_gain = smoothstep((t - T_EMBERS_RETURN) / 4.5)
        breath = 0.5 + 0.5 * np.sin(2 * np.pi * ember_cycles * t / T_END + led_phase)
        ember_level = (0.10 + 0.22 * breath) * (1.0 - z_norm / EMBER_HEIGHT * 0.6)
        spark *= 0.80
        spark[(rng.random(n) < 0.004) & in_embers] = 1.0
        rgb[in_embers] = (
            BLOOD * ember_level[in_embers, None] * 1.6 + EMBER * spark[in_embers, None]
        ) * ember_gain

        # The heartbeat: each beat sends a pulse up the tree and lifts the red higher.
        if T_WAKE <= t < T_SILENCE:
            beat_phase += beat_frequency(t) / fps
            frac = beat_phase % 1.0
            beat = lub_dub(frac)
            possession = smoothstep((t - T_POSSESS) / (T_SILENCE - T_POSSESS))

            climbed = min(beat_phase, slow_beats)
            step = (np.floor(climbed) + smoothstep((climbed % 1.0) / 0.35)) / slow_beats
            front = EMBER_HEIGHT + (0.62 - EMBER_HEIGHT) * min(step, 1.0)
            front += 0.55 * smoothstep((t - T_POSSESS) / 6.0)

            depth = np.clip((front - z_norm) / 0.45, 0.0, 1.0)
            under = smoothstep((front - z_norm) / 0.06)
            heat = depth * (0.30 + 0.35 * beat + 0.55 * possession) + 0.10 * under

            pulse_z = frac * 1.8 * front
            pulse = np.exp(-((z_norm - pulse_z) / 0.055) ** 2) * (1.0 - frac) * under
            heat = heat + 0.75 * pulse

            tremor = smoothstep((t - (T_SILENCE - 4.0)) / 4.0)
            if tremor > 0.0:
                heat = heat + tremor * rng.uniform(-0.35, 0.45, n)

            body = fire_ramp(np.clip(heat, 0.0, 1.0)) * (0.55 + 0.45 * beat)
            rgb = np.maximum(rgb, body)

        # The eye, alone in the dark.
        if T_EYE_OPEN <= t < T_STRIKE:
            openness = smoothstep((t - T_EYE_OPEN) / 1.6)
            for b in BLINKS:
                openness *= 1.0 - np.exp(-((t - b) / 0.07) ** 2)
            rage = smoothstep((t - T_EYE_RAGE) / (T_STRIKE - T_EYE_RAGE))

            gaze = eye_angle + np.interp(t, GAZE_KEYS[:, 0], GAZE_KEYS[:, 1])
            d_eye = np.angle(np.exp(1j * (angle - eye_angle)))
            d_gaze = np.angle(np.exp(1j * (angle - gaze)))
            dz = z_norm - EYE_HEIGHT

            lid = EYE_LID * (1.0 + 0.35 * rage) * openness
            almond = lid * np.clip(1.0 - (d_eye / EYE_HALF_WIDTH) ** 2, 0.0, 1.0)
            inside = (np.abs(d_eye) < EYE_HALF_WIDTH) & (np.abs(dz) < almond)
            pupil_w = 0.24 * (1.0 - 0.45 * rage)
            pupil = inside & (np.abs(d_gaze) < pupil_w)

            glow = np.exp(-(d_gaze / 0.55) ** 2)
            iris = EYE_IRIS + (EYE_CORE - EYE_IRIS) * glow[:, None]
            iris = iris * (1.0 - rage) + RED * rage
            rgb[inside] = iris[inside] * (0.55 + 0.45 * openness)
            rgb[pupil] = BLACK

            aura = np.exp(-(d_eye / 1.4) ** 2) * np.exp(-(dz / 0.28) ** 2)
            aura_rgb = BLOOD * (aura * (0.10 + 0.55 * rage) * openness)[:, None]
            rgb[~inside] = np.maximum(rgb[~inside], aura_rgb[~inside])

        # Strike, then nothing.
        if T_STRIKE <= t < T_BLACKOUT:
            lit = int((t - T_STRIKE) * fps) % 3 != 1
            rgb = np.tile(STRIKE, (n, 1)) if lit else np.zeros((n, 3))

        out = np.clip(rgb, 0, 255).astype(int)
        creator.add_frame([tuple(c) for c in out.tolist()])

        if frame % (fps * 10) == 0:
            print(f"  Progress: {frame // fps}s / {T_END:.0f}s")

    creator.export(output_path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("pos_map")
    parser.add_argument("--output", default="effect_pure_evil.gift")
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--eye-angle", type=float, default=45.0,
                        help="Direction the eye faces, degrees around the tree")
    args = parser.parse_args()

    create_pure_evil(args.pos_map, args.output, fps=args.fps, eye_angle_deg=args.eye_angle)
