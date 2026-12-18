"""Dimensionless regression from GX_CODEX_TOOLCHAIN.md section 12. No drive settings."""
import unittest
from itertools import product
from math import sqrt


SEARCH = (0, 0.35, 0, -0.25, 0)
RESERVED = (0, -0.30, 0, 0.20, 0)
GAINS = tuple(product((0.5, 1, 1.5, 2, 3), (0.03, 0.06, 0.12, 0.18)))
BASELINE = ((0.5, 0.03), (0.5, 0.03))


def evaluate(gains, response, coupling, trajectory):
    (pl, ql), (pr, qr) = gains
    al, ar = response
    left = right = integral_l = integral_r = delayed_l = delayed_r = 0.0
    tracking = mean = difference = 0.0
    for reference in trajectory:
        for _ in range(60):
            le, re = reference - left, reference - right
            ul, ur = pl * le + integral_l, pr * re + integral_r
            if max(abs(ul), abs(ur)) > 1:
                return None
            tracking += (le * le + re * re) / 2
            mean += ((left + right) / 2 - reference) ** 2
            difference += (right - left) ** 2
            cross = coupling * (right - left)
            left += al * (delayed_l - left) + cross
            right += ar * (delayed_r - right) - cross
            integral_l += ql * le
            integral_r += qr * re
            delayed_l, delayed_r = ul, ur
    count = len(trajectory) * 60
    e, d = sqrt(mean / count), sqrt(difference / count)
    return tracking / count, e, d, e + 2 * d


class Coordination(unittest.TestCase):
    def select(self, response):
        scores = {pair: evaluate(pair, response, 0.020, SEARCH) for pair in product(GAINS, repeat=2)}
        accepted = [pair for pair, score in scores.items() if score is not None]
        self.assertEqual((len(scores), len(scores) - len(accepted)), (400, 144))
        return min(accepted, key=lambda p: scores[p][0]), min(accepted, key=lambda p: scores[p][3])

    def test_held_out_trajectory(self):
        tracking, joint = self.select((0.16, 0.08))
        self.assertEqual(tracking, ((2, 0.18), (2, 0.18)))
        self.assertEqual(joint, ((1, 0.18), (2, 0.18)))
        for pair, expected in [
            (BASELINE, (0.109990, 0.014789, 0.139568)),
            (tracking, (0.057952, 0.021671, 0.101293)),
            (joint, (0.063911, 0.007309, 0.078529)),
        ]:
            actual = evaluate(pair, (0.12, 0.055), 0.025, RESERVED)
            self.assertIsNotNone(actual)
            for value, target in zip(actual[1:], expected, strict=True):
                self.assertAlmostEqual(value, target, delta=1e-6)

    def test_mirrored_axes_and_command_limit(self):
        tracking, joint = self.select((0.08, 0.16))
        self.assertEqual(tracking, ((2, 0.18), (2, 0.18)))
        self.assertEqual(joint, ((2, 0.18), (1, 0.18)))
        for gains in [((3, 0.03), BASELINE[0]), (BASELINE[0], (3, 0.03))]:
            self.assertIsNone(evaluate(gains, (0.16, 0.08), 0.020, SEARCH))


if __name__ == "__main__":
    unittest.main()
