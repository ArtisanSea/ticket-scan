#!/usr/bin/env python3
"""Detect, deskew, and save individual tickets from scanned images."""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import cv2
import numpy as np
from PIL import Image
from tqdm import tqdm


SUPPORTED_EXTENSIONS = {".png", ".tif", ".tiff", ".jpg", ".jpeg"}


@dataclass(frozen=True)
class Ticket:
    center_x: float
    center_y: float
    width: float
    height: float
    angle: float
    box: np.ndarray
    contour: np.ndarray


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scan images for tickets, deskew them, and save separate images."
    )
    parser.add_argument("-i", "--input", required=True, type=Path, help="入力画像または画像フォルダ")
    parser.add_argument("-o", "--output", type=Path, default=Path("./output"), help="保存先 (default: ./output)")
    parser.add_argument("-b", "--bg", choices=("black", "white"), default="black", help="スキャン背景色")
    parser.add_argument("-d", "--dpi", type=int, default=600, help="スキャン解像度 (default: 600)")
    parser.add_argument("-p", "--padding", type=int, default=15, help="切り抜きの余白 (px, default: 15)")
    parser.add_argument("-f", "--format", choices=("png", "tiff", "jpg"), default="png", help="出力形式")
    parser.add_argument("--min-mm", type=float, default=20, help="検出する最小辺の長さ (mm)")
    parser.add_argument("--max-mm", type=float, default=160, help="検出する最大辺の長さ (mm)")
    parser.add_argument("-t", "--threshold", type=int, help="固定二値化閾値 (0-255)")
    parser.add_argument("--debug", action="store_true", help="検出枠と連番を描いた画像を保存")
    parser.add_argument(
        "--allow-large-images",
        action="store_true",
        help="信頼できる巨大画像に限り、Pillowの画素数警告・制限を一時的に解除",
    )
    args = parser.parse_args()
    if args.dpi <= 0:
        parser.error("--dpi は1以上を指定してください")
    if args.padding < 0:
        parser.error("--padding は0以上を指定してください")
    if args.min_mm <= 0 or args.max_mm <= 0 or args.min_mm > args.max_mm:
        parser.error("--min-mm と --max-mm は正の値で、min-mm <= max-mm にしてください")
    if args.threshold is not None and not 0 <= args.threshold <= 255:
        parser.error("--threshold は0から255の範囲で指定してください")
    return args


def get_image_paths(input_path: Path) -> list[Path]:
    if input_path.is_file():
        if input_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"対応していない画像形式です: {input_path}")
        return [input_path]
    if input_path.is_dir():
        paths = sorted(
            (path for path in input_path.iterdir() if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS),
            key=lambda path: path.name.lower(),
        )
        stems: set[str] = set()
        for path in paths:
            stem = path.stem.casefold()
            if stem in stems:
                raise ValueError(
                    f"同じ出力ファイル名になる画像が複数あります: {path.stem} "
                    "(入力フォルダ内でファイル名を変更してください)"
                )
            stems.add(stem)
        return paths
    raise FileNotFoundError(f"入力パスが見つかりません: {input_path}")


def _odd_kernel_size(size: float) -> int:
    result = max(3, int(round(size)))
    return result if result % 2 else result + 1


def make_mask(gray: np.ndarray, bg: str, dpi: int, threshold: int | None) -> np.ndarray:
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    if bg == "black":
        if threshold is None:
            _, mask = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        else:
            _, mask = cv2.threshold(blurred, threshold, 255, cv2.THRESH_BINARY)
    elif threshold is not None:
        _, mask = cv2.threshold(blurred, threshold, 255, cv2.THRESH_BINARY_INV)
    else:
        block_size = _odd_kernel_size(dpi * 5 / 25.4)
        block_size = min(block_size, min(gray.shape) if min(gray.shape) % 2 else min(gray.shape) - 1)
        if block_size < 3:
            block_size = 3
        mask = cv2.adaptiveThreshold(
            blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block_size, 10
        )

    if bg == "white":
        join_size = max(3, int(round(dpi * 1.5 / 25.4)))
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (join_size, join_size))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    return mask


def detect_tickets(
    image: np.ndarray,
    bg: str,
    dpi: int,
    min_mm: float,
    max_mm: float,
    threshold: int | None,
) -> tuple[list[Ticket], np.ndarray]:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    mask = make_mask(gray, bg, dpi, threshold)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    pixels_per_mm = dpi / 25.4
    min_pixels = min_mm * pixels_per_mm
    max_pixels = max_mm * pixels_per_mm
    tickets: list[Ticket] = []

    for contour in contours:
        rectangle = cv2.minAreaRect(contour)
        (center_x, center_y), (rect_width, rect_height), _ = rectangle
        if rect_width <= 0 or rect_height <= 0:
            continue
        box = cv2.boxPoints(rectangle)
        edge_lengths = [
            float(np.linalg.norm(box[(index + 1) % 4] - box[index])) for index in range(4)
        ]
        long_edge_index = int(np.argmax(edge_lengths))
        long_edge = box[(long_edge_index + 1) % 4] - box[long_edge_index]
        width = max(edge_lengths)
        height = min(edge_lengths)
        if height < min_pixels or width > max_pixels:
            continue
        angle = math.degrees(math.atan2(float(long_edge[1]), float(long_edge[0])))
        if angle > 90:
            angle -= 180
        elif angle < -90:
            angle += 180
        tickets.append(
            Ticket(
                float(center_x),
                float(center_y),
                width,
                height,
                angle,
                box.astype(np.int32),
                contour,
            )
        )

    tickets = _sort_reading_order(tickets)
    return tickets, mask


def _sort_reading_order(tickets: list[Ticket]) -> list[Ticket]:
    rows: list[list[Ticket]] = []
    for ticket in sorted(tickets, key=lambda item: (item.center_y, item.center_x)):
        matching_row: list[Ticket] | None = None
        for row in rows:
            row_center = float(np.median([item.center_y for item in row]))
            row_height = float(np.median([float(np.ptp(item.box[:, 1])) for item in row]))
            ticket_vertical_size = float(np.ptp(ticket.box[:, 1]))
            if abs(ticket.center_y - row_center) <= 0.5 * max(ticket_vertical_size, row_height):
                matching_row = row
                break
        if matching_row is None:
            rows.append([ticket])
        else:
            matching_row.append(ticket)
    rows.sort(key=lambda row: float(np.median([item.center_y for item in row])))
    return [ticket for row in rows for ticket in sorted(row, key=lambda item: item.center_x)]


def crop_ticket(image: np.ndarray, ticket: Ticket, padding: int, bg: str) -> np.ndarray:
    height, width = image.shape[:2]
    x_min = max(0, int(math.floor(float(ticket.box[:, 0].min()))) - padding - 2)
    y_min = max(0, int(math.floor(float(ticket.box[:, 1].min()))) - padding - 2)
    x_max = min(width, int(math.ceil(float(ticket.box[:, 0].max()))) + padding + 3)
    y_max = min(height, int(math.ceil(float(ticket.box[:, 1].max()))) + padding + 3)
    source = image[y_min:y_max, x_min:x_max]

    output_width = max(1, int(math.ceil(ticket.width)) + 2 * padding)
    output_height = max(1, int(math.ceil(ticket.height)) + 2 * padding)
    local_center = (ticket.center_x - x_min, ticket.center_y - y_min)
    matrix = cv2.getRotationMatrix2D(local_center, ticket.angle, 1.0)
    matrix[0, 2] += output_width / 2 - local_center[0]
    matrix[1, 2] += output_height / 2 - local_center[1]
    border = (0, 0, 0) if bg == "black" else (255, 255, 255)
    return cv2.warpAffine(
        source,
        matrix,
        (output_width, output_height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=border,
    )


def save_image(crop: np.ndarray, path: Path, output_format: str, dpi: tuple[float, float]) -> None:
    rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
    image = Image.fromarray(rgb)
    options: dict[str, object] = {"dpi": dpi}
    if output_format == "png":
        options["compress_level"] = 3
        image.save(path, format="PNG", **options)
    elif output_format == "tiff":
        options["compression"] = "tiff_lzw"
        image.save(path, format="TIFF", **options)
    else:
        options.update({"quality": 95, "subsampling": 0, "optimize": True})
        image.save(path, format="JPEG", **options)


def read_dpi(
    path: Path, fallback_dpi: int, allow_large_images: bool = False
) -> tuple[float, float]:
    previous_limit = Image.MAX_IMAGE_PIXELS
    if allow_large_images:
        Image.MAX_IMAGE_PIXELS = None
    try:
        with Image.open(path) as source:
            dpi = source.info.get("dpi")
    finally:
        if allow_large_images:
            Image.MAX_IMAGE_PIXELS = previous_limit
    if isinstance(dpi, tuple) and len(dpi) >= 2 and dpi[0] > 0 and dpi[1] > 0:
        return float(dpi[0]), float(dpi[1])
    return float(fallback_dpi), float(fallback_dpi)


def draw_debug(image: np.ndarray, tickets: list[Ticket]) -> np.ndarray:
    debug = image.copy()
    for index, ticket in enumerate(tickets, start=1):
        cv2.drawContours(debug, [ticket.contour], -1, (255, 0, 0), 2)
        cv2.polylines(debug, [ticket.box], True, (0, 0, 255), 3)
        anchor = (int(ticket.center_x), int(ticket.center_y))
        cv2.putText(debug, f"{index:03d}", anchor, cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 255), 3)
    return debug


def process_image(path: Path, args: argparse.Namespace) -> int:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"画像を読み込めません: {path}")
    try:
        dpi = read_dpi(path, args.dpi, args.allow_large_images)
        tickets, _ = detect_tickets(
            image, args.bg, args.dpi, args.min_mm, args.max_mm, args.threshold
        )
        args.output.mkdir(parents=True, exist_ok=True)
        if not tickets:
            print(
                f"警告: {path.name} からきっぷを検出できませんでした。"
                " --debug で画像を確認するか、--threshold の値を調整してください。",
                file=sys.stderr,
            )
        extension = "jpg" if args.format == "jpg" else args.format
        for index, ticket in enumerate(tickets, start=1):
            crop = crop_ticket(image, ticket, args.padding, args.bg)
            output_path = args.output / f"{path.stem}_{index:03d}.{extension}"
            save_image(crop, output_path, args.format, dpi)
        if args.debug:
            debug_path = args.output / f"debug_{path.stem}.jpg"
            cv2.imwrite(str(debug_path), draw_debug(image, tickets), [cv2.IMWRITE_JPEG_QUALITY, 90])
        return len(tickets)
    finally:
        del image


def process_paths(paths: Iterable[Path], args: argparse.Namespace) -> int:
    path_list = list(paths)
    if not path_list:
        print(f"入力画像がありません: {args.input}", file=sys.stderr)
        return 0
    args.output.mkdir(parents=True, exist_ok=True)
    errors = 0
    total = 0
    for path in tqdm(path_list, desc="画像を処理中", unit="枚"):
        try:
            total += process_image(path, args)
        except (OSError, ValueError, Image.DecompressionBombError, cv2.error) as error:
            print(f"エラー: {path}: {error}", file=sys.stderr)
            errors += 1
    print(f"完了: {total} 枚のきっぷを保存しました。")
    return 1 if errors else 0


def main() -> int:
    args = parse_args()
    try:
        paths = get_image_paths(args.input)
    except (FileNotFoundError, ValueError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 2
    return process_paths(paths, args)


if __name__ == "__main__":
    raise SystemExit(main())
