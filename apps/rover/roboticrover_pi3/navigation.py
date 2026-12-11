"""Shared limits for station AprilTag navigation; no camera or hardware imports."""
from dataclasses import dataclass
import math
import os

NAVIGATION_OBSERVATION_MAX_AGE = .75
AUTONOMOUS_IGNORED_TAGS = frozenset({0})


@dataclass(frozen=True)
class NavigationConfig:
    clearance_m: float = .10
    uncertainty_m: float = .08
    max_pwm: int = 160
    min_pwm: int = 160
    turn_pwm: int = 65
    frame_age_s: float = NAVIGATION_OBSERVATION_MAX_AGE
    lease_ms: int = 300
    arrival_hold_s: float = .30

    @property
    def stop_distance_m(self):
        return self.clearance_m + self.uncertainty_m

    def __post_init__(self):
        if not all(math.isfinite(v) for v in (self.clearance_m, self.uncertainty_m,
                                             self.frame_age_s, self.arrival_hold_s)):
            raise ValueError("Limites de navegação devem ser finitos")
        if not (.05 <= self.clearance_m <= 1 and .05 <= self.uncertainty_m <= .20
                and 0 < self.min_pwm <= self.max_pwm <= 255 and 0 < self.turn_pwm <= self.max_pwm
                and .1 <= self.frame_age_s <= NAVIGATION_OBSERVATION_MAX_AGE and 100 <= self.lease_ms <= 300
                and .2 <= self.arrival_hold_s <= 2):
            raise ValueError("Limites de navegação AprilTag inválidos")

    @classmethod
    def from_env(cls):
        return cls(clearance_m=float(os.getenv('NAVIGATION_CLEARANCE_M', '.10')),
                   uncertainty_m=float(os.getenv('NAVIGATION_UNCERTAINTY_M', '.08')),
                   max_pwm=int(os.getenv('NAVIGATION_MAX_PWM', '160')),
                   min_pwm=int(os.getenv('NAVIGATION_MIN_PWM', '160')),
                   turn_pwm=int(os.getenv('NAVIGATION_TURN_PWM', '65')))

    def wheels(self, tag, *, linear_pwm=None, angular_pwm=None):
        """Camera x points right; logical positive wheel PWM moves forward."""
        distance, x, z = tag['distance_m'], tag['x_m'], tag['depth_m']
        if distance <= self.stop_distance_m:
            return 0, 0
        angle = tag.get('bearing_rad', math.atan2(x, z))
        linear = self.max_pwm if linear_pwm is None else linear_pwm
        angular = self.turn_pwm if angular_pwm is None else angular_pwm
        if abs(angle) > .22:
            turn = angular if angle > 0 else -angular
            return turn, -turn
        correction = round(angular * angle / .22)
        return (max(0, min(linear, linear + correction)),
                max(0, min(linear, linear - correction)))
