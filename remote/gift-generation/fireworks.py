#!/usr/bin/env python3
"""
Fireworks Animation

Rockets rise from the base of the tree, burst at a point inside it, and bloom
outward as a soft expanding shell before decaying into twinkling embers that
sink slowly.

Tuned for a sparse LED volume (~4 cm neighbour spacing, ~0.1 tree-heights of
usable resolution): features are wide and soft, and at most two fireworks are
on the tree at once. All sizes are fractions of the tree height, so the
pattern is independent of the position map's units.
"""

import argparse
import numpy as np
from gift_creator import GIFTCreator

ROCKET_COLOR = np.array([255, 170, 60], float)  # warm gold
FLASH_COLOR = np.array([255, 240, 220], float)  # near white
EMBER_TINT = np.array([255, 150, 40], float)  # embers drift toward gold

PALETTE = [
    (255, 25, 10),  # red
    (255, 160, 20),  # gold
    (20, 255, 50),  # green
    (30, 70, 255),  # blue
    (170, 30, 255),  # purple
    (20, 220, 255),  # cyan
    (210, 210, 255),  # silver
]

# Timing (seconds)
LAUNCH_TIME = (0.9, 1.3)  # rocket rise time range
GAP_TIME = (1.0, 2.2)  # burst-to-next-launch delay range
BURST_LIFE = 3.5  # time from burst until the event is fully dark
FLASH_TAU = 0.08  # flash decay
SHELL_TAU = 0.7  # shell brightness decay
SHELL_GROW_TAU = 0.35  # shell expansion slows with this time constant
EMBER_TAU = 1.5  # ember brightness decay
EMBER_RAMP = 0.15  # embers fade in over this long after the burst

# Sizes (fractions of tree height)
ROCKET_SIGMA = 0.05
TRAIL_STEPS = 4  # trail = blobs at the rocket's recent positions
TRAIL_DT = 0.04  # seconds between trail samples
TRAIL_DECAY = 0.55  # weight multiplier per trail step
FLASH_SIGMA = 0.12
SHELL_RADIUS = 0.3  # final shell radius
SHELL_WIDTH = 0.08  # keep >= ~2x LED spacing or the shell flickers
EMBER_DROP = 0.15  # how far the ember cloud sinks over BURST_LIFE
EMBER_FRACTION = 0.5  # share of LEDs inside the bloom that can sparkle
MIN_BURST_SEPARATION = 0.25  # consecutive bursts land at least this far apart

BLACK_FLOOR = 4  # channel values below this are cut to 0 so tails end cleanly


def gaussian_blob(positions, center, sigma):
    """Brightness 0..1 of each LED for a Gaussian blob at center."""
    d2 = np.sum((positions - center) ** 2, axis=1)
    return np.exp(-d2 / (2 * sigma ** 2))


class Firework:
    """One rocket + burst + embers, rendered as a function of absolute time."""

    def __init__(self, start, launch_time, origin, target, color, height, rng, n_leds):
        self.start = start
        self.launch_time = launch_time
        self.origin = origin
        self.target = target
        self.color = np.array(color, float)
        self.ember_color = 0.5 * self.color + 0.5 * EMBER_TINT
        self.h = height
        self.end = start + launch_time + BURST_LIFE

        # Per-LED twinkle parameters, fixed for this firework
        self.ember_mask = rng.random(n_leds) < EMBER_FRACTION
        self.twinkle_freq = rng.uniform(2.0, 6.0, n_leds)  # Hz
        self.twinkle_phase = rng.uniform(0, 2 * np.pi, n_leds)

    def rocket_pos(self, t):
        """Rocket head position at time t after launch (ease-out: decelerates as it climbs)."""
        u = np.clip(t / self.launch_time, 0.0, 1.0)
        s = 1 - (1 - u) ** 2
        return self.origin + s * (self.target - self.origin)

    def render(self, t_abs, positions):
        """Return (N, 3) float RGB contribution at absolute time t_abs."""
        out = np.zeros((len(positions), 3))
        t = t_abs - self.start
        if t < 0 or t_abs >= self.end:
            return out

        h = self.h
        if t < self.launch_time:
            glow = np.zeros(len(positions))
            for k in range(TRAIL_STEPS + 1):
                tk = t - k * TRAIL_DT
                if tk < 0:
                    break
                blob = gaussian_blob(positions, self.rocket_pos(tk), ROCKET_SIGMA * h)
                glow = np.maximum(glow, blob * TRAIL_DECAY ** k)  # max, not sum, so the trail doesn't outshine the head
            out += glow[:, None] * ROCKET_COLOR
            return out

        tb = t - self.launch_time  # time since burst

        flash = np.exp(-tb / FLASH_TAU) * gaussian_blob(positions, self.target, FLASH_SIGMA * h)
        out += flash[:, None] * FLASH_COLOR

        radius = SHELL_RADIUS * h * (1 - np.exp(-tb / SHELL_GROW_TAU))
        d = np.linalg.norm(positions - self.target, axis=1)
        shell = np.exp(-((d - radius) / (SHELL_WIDTH * h)) ** 2) * np.exp(-tb / SHELL_TAU)
        out += shell[:, None] * self.color

        # Embers: LEDs the shell has passed, measured from a slowly sinking center
        sink = EMBER_DROP * h * (tb / BURST_LIFE) ** 2
        ember_center = self.target - np.array([0.0, 0.0, sink])
        d_ember = np.linalg.norm(positions - ember_center, axis=1)
        inside = np.clip((radius + 0.5 * SHELL_WIDTH * h - d_ember) / (SHELL_WIDTH * h), 0.0, 1.0)  # soft edge
        twinkle = (0.5 + 0.5 * np.sin(2 * np.pi * self.twinkle_freq * tb + self.twinkle_phase)) ** 4
        envelope = min(tb / EMBER_RAMP, 1.0) * np.exp(-tb / EMBER_TAU)
        embers = inside * twinkle * self.ember_mask * envelope
        out += embers[:, None] * self.ember_color

        return out


def pick_target(positions, mapped, z_min, height, rng, previous):
    """Pick a burst point at a real LED in the upper body of the tree, away from the edge."""
    z_rel = (positions[:, 2] - z_min) / height
    rho = np.linalg.norm(positions[:, :2], axis=1)
    rho_limit = np.median(rho[mapped])
    candidates = np.where(mapped & (z_rel > 0.35) & (z_rel < 0.85) & (rho <= rho_limit))[0]
    if len(candidates) == 0:
        candidates = np.where(mapped)[0]

    for _ in range(20):
        target = positions[rng.choice(candidates)]
        if previous is None or np.linalg.norm(target - previous) >= MIN_BURST_SEPARATION * height:
            return target
    return target


def schedule_fireworks(positions, mapped, duration, rng):
    """
    Lay out fireworks back to back for roughly `duration` seconds.

    Returns (fireworks, loop_length). The loop length is where the next launch
    would have been, so the seam has a normal gap; tails of fireworks that run
    past it are wrapped onto the start of the loop when rendering.
    """
    z_min = positions[mapped, 2].min()
    height = positions[mapped, 2].max() - z_min

    fireworks = []
    t = 0.0
    previous_target = None
    previous_color = None
    while t < duration:
        launch = rng.uniform(*LAUNCH_TIME)
        target = pick_target(positions, mapped, z_min, height, rng, previous_target)
        origin = np.array([0.3 * target[0], 0.3 * target[1], z_min])  # rise from near the trunk base
        color = PALETTE[rng.integers(len(PALETTE))]
        while color == previous_color:
            color = PALETTE[rng.integers(len(PALETTE))]

        fireworks.append(Firework(t, launch, origin, target, color, height, rng, len(positions)))
        previous_target, previous_color = target, color
        t += launch + rng.uniform(*GAP_TIME)
    return fireworks, t


def create_animation(position_map_path, output_path, framerate=30.0, duration=60.0, seed=2025):
    """Generate the fireworks GIFT file."""
    print("Creating Fireworks Animation")
    print("=" * 60)
    print(f"Position map: {position_map_path}")
    print(f"Output: {output_path}")
    print(f"Target duration: {duration}s @ {framerate}fps, seed {seed}")
    print()

    creator = GIFTCreator(framerate=framerate)
    creator.load_position_map(position_map_path)
    positions = creator.get_positions_array()
    mapped = np.array([creator.is_mapped(i) for i in range(creator.led_count)])

    rng = np.random.default_rng(seed)
    fireworks, loop_length = schedule_fireworks(positions, mapped, duration, rng)
    num_frames = int(round(loop_length * framerate))
    loop_length = num_frames / framerate  # snap to whole frames
    print(f"Scheduled {len(fireworks)} fireworks, loop length {loop_length:.2f}s")

    for frame_idx in range(num_frames):
        t = frame_idx / framerate
        rgb = np.zeros((len(positions), 3))
        for fw in fireworks:
            rgb += fw.render(t, positions)  # render() is dark outside the firework's lifetime
            rgb += fw.render(t + loop_length, positions)  # tail wrapped from the end of the loop
        rgb = np.clip(rgb, 0, 255).astype(int)
        rgb[rgb < BLACK_FLOOR] = 0
        creator.add_frame([tuple(int(c) for c in px) for px in rgb])  # plain ints for the CSV writer

        if (frame_idx + 1) % (int(framerate) * 10) == 0 or frame_idx == num_frames - 1:
            print(f"  Progress: {100 * (frame_idx + 1) / num_frames:5.1f}% ({frame_idx + 1}/{num_frames} frames)")

    print()
    creator.export(output_path, loop=True)
    print()
    print("To preview:")
    print(f"  python3 simulate_gift.py {output_path} {position_map_path}")


def main():
    parser = argparse.ArgumentParser(
        description='Create a fireworks animation',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 fireworks.py 2025-tree-positions.json
  python3 fireworks.py 2025-tree-positions.json --duration 120 --seed 7
        """
    )
    parser.add_argument('position_map', help='Position map JSON file')
    parser.add_argument('--output', type=str, default='fireworks.gift',
                        help='Output GIFT file (default: fireworks.gift)')
    parser.add_argument('--framerate', type=float, default=30.0,
                        help='Frames per second (default: 30.0)')
    parser.add_argument('--duration', type=float, default=60.0,
                        help="Approximate loop length in seconds; snapped to the firework schedule (default: 60)")
    parser.add_argument('--seed', type=int, default=2025,
                        help='Random seed; change for a different show (default: 2025)')
    args = parser.parse_args()

    create_animation(args.position_map, args.output, args.framerate, args.duration, args.seed)


if __name__ == '__main__':
    main()
