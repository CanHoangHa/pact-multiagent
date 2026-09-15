from __future__ import annotations

import math
import unittest

from pact_artifact.game import ActivationPolicy, GameConfig, PactRunConfig


class GameConfigTests(unittest.TestCase):
    def test_gamma_must_be_numeric_finite_and_nonnegative(self) -> None:
        self.assertEqual(GameConfig(gamma=0).gamma, 0)
        for value in (True, "1.0", None):
            with self.subTest(value=value), self.assertRaises(TypeError):
                GameConfig(gamma=value)  # type: ignore[arg-type]
        for value in (-1.0, math.nan, math.inf):
            with self.subTest(value=value), self.assertRaises(ValueError):
                GameConfig(gamma=value)


class PactRunConfigTests(unittest.TestCase):
    def test_activation_limits_require_integers_in_range(self) -> None:
        for value in (True, 1.5):
            with self.subTest(field="max_activations", value=value):
                with self.assertRaises(TypeError):
                    PactRunConfig(max_activations=value)  # type: ignore[arg-type]
            with self.subTest(field="max_cas_attempts", value=value):
                with self.assertRaises(TypeError):
                    PactRunConfig(
                        1, max_cas_attempts=value  # type: ignore[arg-type]
                    )

        with self.assertRaises(ValueError):
            PactRunConfig(max_activations=-1)
        with self.assertRaises(ValueError):
            PactRunConfig(1, max_cas_attempts=0)

    def test_epsilon_and_temperature_use_strict_numeric_validation(self) -> None:
        for field in ("epsilon", "temperature"):
            for value in (True, "1.0", None):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(TypeError):
                        PactRunConfig(1, **{field: value})
            for value in (-1.0, math.nan, math.inf):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ValueError):
                        PactRunConfig(1, **{field: value})

    def test_activation_policy_requires_the_enum(self) -> None:
        self.assertEqual(
            PactRunConfig(
                1, activation_policy=ActivationPolicy.UNIFORM_RANDOM
            ).activation_policy,
            ActivationPolicy.UNIFORM_RANDOM,
        )
        with self.assertRaises(TypeError):
            PactRunConfig(
                1,
                activation_policy="uniform_random",  # type: ignore[arg-type]
            )
