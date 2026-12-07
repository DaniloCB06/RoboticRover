"""Save reusable camera intrinsics from chessboard images; never opens a camera."""
import argparse
import glob
import json
import math
from pathlib import Path


def calibrate(images, output, board=(8, 5), *, force=False):
    if output.exists() and not force:
        print(f"Calibração já salva em {output}; nenhuma imagem precisa ser processada novamente.")
        return
    import cv2 as cv
    import numpy as np

    pattern = np.zeros((board[0] * board[1], 3), dtype=np.float32)
    pattern[:, :2] = np.mgrid[0:board[0], 0:board[1]].T.reshape(-1, 2)
    object_points, image_points, accepted = [], [], []
    image_size = None
    criteria = (cv.TERM_CRITERIA_EPS + cv.TERM_CRITERIA_MAX_ITER, 30, .001)
    for name in sorted(glob.glob(images)):
        image = cv.imread(name, cv.IMREAD_GRAYSCALE)
        if image is None:
            continue
        size = (image.shape[1], image.shape[0])
        if image_size is not None and size != image_size:
            raise ValueError("As imagens precisam ter a mesma resolução e ser da câmera do Rover")
        found, corners = cv.findChessboardCorners(image, board)
        if not found:
            continue
        image_size = size
        object_points.append(pattern.copy())
        image_points.append(cv.cornerSubPix(image, corners, (11, 11), (-1, -1), criteria))
        accepted.append(str(Path(name)))
    if len(accepted) < 3:
        raise ValueError("São necessárias pelo menos 3 imagens utilizáveis do tabuleiro, em posições diferentes")
    rms, matrix, distortion, _, _ = cv.calibrateCamera(object_points, image_points, image_size, None, None)
    if not math.isfinite(rms) or not np.isfinite(matrix).all() or not np.isfinite(distortion).all():
        raise ValueError("A calibração não produziu parâmetros válidos")
    payload = {"camera_matrix": matrix.tolist(), "dist_coeffs": distortion.reshape(-1).tolist(),
               "image_size": list(image_size), "reprojection_rms": float(rms),
               "chessboard_inner_corners": list(board), "images_used": accepted}
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(output)
    print(f"Calibração salva em {output} ({len(accepted)} imagens, RMS {rms:.3f} px).")
    print("A estação reutilizará esse arquivo. As imagens não serão necessárias em cada inicialização.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", default="*.jpg", help="Padrão das imagens, entre aspas")
    parser.add_argument("--output", type=Path, default=Path(".runtime/camera-calibration.json"))
    parser.add_argument("--columns", type=int, default=8, help="Cantos internos por linha")
    parser.add_argument("--rows", type=int, default=5, help="Cantos internos por coluna")
    parser.add_argument("--force", action="store_true", help="Recalcular e substituir uma calibração existente")
    args = parser.parse_args()
    if args.columns < 2 or args.rows < 2:
        parser.error("O tabuleiro precisa ter pelo menos 2 cantos internos por dimensão")
    try:
        calibrate(args.images, args.output, (args.columns, args.rows), force=args.force)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
