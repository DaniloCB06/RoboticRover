"""Shared limits for station AprilTag navigation; no camera or hardware imports."""
from dataclasses import dataclass
import math
import os


@dataclass(frozen=True)
class NavigationConfig:
    clearance_m: float = .10
    uncertainty_m: float = .08
    max_pwm: int = 160
    min_pwm: int = 160
    turn_pwm: int = 65
    frame_age_s: float = .35
    lease_ms: int = 250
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
                and .1 <= self.frame_age_s <= .5 and 100 <= self.lease_ms <= 300
                and .2 <= self.arrival_hold_s <= 2):
            raise ValueError("Limites de navegação AprilTag inválidos")

    @classmethod
    def from_env(cls):
        return cls(clearance_m=float(os.getenv('NAVIGATION_CLEARANCE_M', '.10')),
                   uncertainty_m=float(os.getenv('NAVIGATION_UNCERTAINTY_M', '.08')),
                   max_pwm=int(os.getenv('NAVIGATION_MAX_PWM', '160')),
                   min_pwm=int(os.getenv('NAVIGATION_MIN_PWM', '160')),
                   turn_pwm=int(os.getenv('NAVIGATION_TURN_PWM', '65')))

    def wheels(self, tag):
        """Camera x points right; logical positive wheel PWM moves forward."""
        distance, x, z = tag['distance_m'], tag['x_m'], tag['depth_m']
        if distance <= self.stop_distance_m:
            return 0, 0
        angle = math.atan2(x, z)
        if abs(angle) > .22:
            turn = self.turn_pwm if angle > 0 else -self.turn_pwm
            return turn, -turn
        # Reduce the requested PWM near the tag, without an acceleration ramp/PID.
        fraction = min(1., (distance - self.stop_distance_m) / .30)
        forward = round(self.min_pwm + fraction * (self.max_pwm - self.min_pwm))
        correction = round(self.turn_pwm * angle / .22)
        return (max(0, min(self.max_pwm, forward + correction)),
                max(0, min(self.max_pwm, forward - correction)))
