"""AprilTag pose and overlay coordinates for the base station; no motor I/O."""
import json
import math
import os
from pathlib import Path


class AprilTagDetector:
    def __init__(self, family):
        import cv2
        import numpy as np
        from pupil_apriltags import Detector

        self.cv, self.np = cv2, np
        self.family = family
        self.tag_size_m = float(os.getenv("STATION_TAG_SIZE_M", "0.05"))
        if not math.isfinite(self.tag_size_m) or self.tag_size_m <= 0:
            raise ValueError("STATION_TAG_SIZE_M deve ser o lado preto da tag, em metros")
        calibration = os.getenv("STATION_CAMERA_CALIBRATION", "").strip()
        default_calibration = Path(".runtime/camera-calibration.json")
        if not calibration and default_calibration.is_file():
            calibration = str(default_calibration)
        self.calibrated = bool(calibration)
        if calibration:
            values = json.loads(Path(calibration).read_text(encoding="utf-8"))
            self.matrix = np.asarray(values["camera_matrix"], dtype=float)
            self.distortion = np.asarray(values["dist_coeffs"], dtype=float).reshape(-1)
            self.image_size = values["image_size"]
        else:
            # Same provisional intrinsics as vision/seguidor_apriltag_pi3.py.
            params = [float(value) for value in os.getenv("STATION_CAMERA_PARAMS", "600,600,320,240").split(",")]
            if len(params) != 4:
                raise ValueError("STATION_CAMERA_PARAMS deve conter fx,fy,cx,cy")
            fx, fy, cx, cy = params
            self.matrix = np.asarray([[fx, 0, cx], [0, fy, cy], [0, 0, 1]], dtype=float)
            self.distortion = np.zeros(5)
            self.image_size = [int(value) for value in os.getenv("STATION_CAMERA_SIZE", "640,480").split(",")]
        if (self.matrix.shape != (3, 3) or not np.isfinite(self.matrix).all()
                or self.matrix[0, 0] <= 0 or self.matrix[1, 1] <= 0
                or not np.allclose(self.matrix[2], [0, 0, 1])
                or self.matrix[0, 1] != 0 or self.matrix[1, 0] != 0
                or self.distortion.size not in {4, 5, 8, 12, 14} or not np.isfinite(self.distortion).all()
                or len(self.image_size) != 2 or any(type(value) is not int or value <= 0 for value in self.image_size)):
            raise ValueError("Calibração inválida: confira camera_matrix, dist_coeffs e image_size")
        if not (0 <= self.matrix[0, 2] <= self.image_size[0] and 0 <= self.matrix[1, 2] <= self.image_size[1]):
            raise ValueError("O centro óptico deve estar dentro da resolução de calibração")
        self.detector = Detector(families=family, nthreads=1, quad_decimate=1.0,
                                 quad_sigma=0.0, refine_edges=1, decode_sharpening=0.25, debug=0)
        half = self.tag_size_m / 2
        # AprilTag canonical corner order matches OpenCV IPPE_SQUARE's object order.
        self.object_corners = np.asarray([[-half, half, 0], [half, half, 0],
                                          [half, -half, 0], [-half, -half, 0]], dtype=np.float64)

    def _estimate_pose(self, corners, matrix):
        cv, np = self.cv, self.np
        for method in (cv.SOLVEPNP_IPPE_SQUARE, cv.SOLVEPNP_ITERATIVE):
            try:
                ok, rotation, translation = cv.solvePnP(self.object_corners,
                    np.ascontiguousarray(corners, dtype=np.float64), matrix, np.zeros(5), flags=method)
                if not ok or not np.isfinite(rotation).all() or not np.isfinite(translation).all():
                    continue
                pose = np.asarray(translation).reshape(3)
                if pose[2] <= 0:
                    continue
                projected = cv.projectPoints(self.object_corners, rotation, translation, matrix, np.zeros(5))[0].reshape(4, 2)
                error = float(np.sqrt(np.mean(np.sum((projected - corners) ** 2, axis=1))))
                if math.isfinite(error) and error <= 5:
                    return pose, error
            except cv.error:
                continue
        return None, None

    def detect(self, frame):
        cv, np = self.cv, self.np
        width, height = frame.width, frame.height
        if self.calibrated and not math.isclose(width / height, self.image_size[0] / self.image_size[1], rel_tol=.01):
            raise ValueError("O vídeo tem proporção diferente da calibração da câmera")
        matrix = self.matrix.copy()
        matrix[0] *= width / self.image_size[0]
        matrix[1] *= height / self.image_size[1]
        gray = frame.to_ndarray(format="gray")
        distorted = bool(np.any(self.distortion))
        if distorted:
            gray = cv.undistort(gray, matrix, self.distortion, None, matrix)
        # Native orthogonal-iteration pose emitted repeated "more than one new minima"
        # failures in the field. Decode IDs/corners there and solve the square pose in OpenCV.
        tags = self.detector.detect(np.ascontiguousarray(gray), estimate_tag_pose=False)
        boxes = []
        for tag in tags:
            if tag.hamming != 0:
                continue
            corners = np.asarray(tag.corners, dtype=float)
            if corners.shape != (4, 2) or not np.isfinite(corners).all():
                continue
            pose, reprojection_error = self._estimate_pose(corners, matrix)
            if pose is None:
                continue
            center = np.asarray(tag.center, dtype=float).reshape(-1)
            if center.shape != (2,) or not np.isfinite(center).all():
                continue
            bearing = math.atan2(float(center[0] - matrix[0, 2]), float(matrix[0, 0]))
            if distorted:
                # The operator watches the original stream, not the rectified image.
                rays = np.column_stack(((corners[:, 0] - matrix[0, 2]) / matrix[0, 0],
                                        (corners[:, 1] - matrix[1, 2]) / matrix[1, 1], np.ones(4)))
                corners = cv.projectPoints(rays, np.zeros(3), np.zeros(3), matrix, self.distortion)[0].reshape(4, 2)
            if not np.isfinite(corners).all():
                continue
            x1, y1 = corners.min(axis=0)
            x2, y2 = corners.max(axis=0)
            xyxy = [max(0., min(1., float(value))) for value in (x1 / width, y1 / height, x2 / width, y2 / height)]
            if xyxy[2] <= xyxy[0] or xyxy[3] <= xyxy[1]:
                continue
            distance = float(np.linalg.norm(pose))
            if not math.isfinite(distance) or distance <= 0:
                continue
            boxes.append({"id": int(tag.tag_id), "xyxy": xyxy,
                          "corners": [[float(x / width), float(y / height)] for x, y in corners],
                          "distance_m": distance, "x_m": float(pose[0]),
                          "bearing_rad": bearing, "reprojection_error_px": round(reprojection_error, 3),
                          "depth_m": float(pose[2]), "estimated": not self.calibrated})
        return sorted(boxes, key=lambda box: box["distance_m"])[:32]
