"""Browser interface for the ticket image cropper."""

from __future__ import annotations

import argparse
import re
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path, PureWindowsPath
from typing import Protocol

import streamlit as st
from PIL import Image

import crop_tickets


class UploadedImage(Protocol):
    name: str
    size: int

    def getvalue(self) -> bytes: ...


MAX_FILES = 5
MAX_TOTAL_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
SUPPORTED_FORMATS = {"JPEG", "PNG", "TIFF"}


def _safe_input_path(filename: str, index: int, directory: Path) -> Path:
    basename = PureWindowsPath(filename).name
    suffix = Path(basename).suffix.lower()
    if suffix not in crop_tickets.SUPPORTED_EXTENSIONS:
        raise ValueError(f"対応していない画像形式です: {filename}")

    stem = Path(basename).stem
    safe_stem = re.sub(r"[^\w.-]+", "_", stem, flags=re.UNICODE).strip(" ._")
    if not safe_stem:
        safe_stem = f"scan_{index:02d}"
    return directory / f"{safe_stem}_{index:02d}{suffix}"


def _validate_image(path: Path) -> tuple[int, int]:
    with Image.open(path) as image:
        if image.format not in SUPPORTED_FORMATS:
            raise ValueError(f"対応していない画像形式です: {path.name}")
        width, height = image.size
    if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
        raise ValueError(
            f"{path.name}: 画像は最大 {MAX_IMAGE_PIXELS:,} 画素まで処理できます"
        )
    return width, height


def _process_uploads(
    uploads: list[UploadedImage],
    args: argparse.Namespace,
) -> tuple[bytes, list[tuple[str, int | str]], int]:
    total_bytes = sum(upload.size for upload in uploads)
    if len(uploads) > MAX_FILES:
        raise ValueError(f"一度にアップロードできる画像は{MAX_FILES}枚までです")
    if total_bytes > MAX_TOTAL_UPLOAD_BYTES:
        raise ValueError("画像の合計サイズは100 MB以下にしてください")

    results: list[tuple[str, int | str]] = []
    archive_buffer = BytesIO()
    with tempfile.TemporaryDirectory(prefix="ticket-scan-") as temporary_directory:
        root = Path(temporary_directory)
        input_directory = root / "input"
        output_directory = root / "output"
        input_directory.mkdir()
        output_directory.mkdir()
        args.output = output_directory

        for index, upload in enumerate(uploads, start=1):
            try:
                input_path = _safe_input_path(upload.name, index, input_directory)
                input_path.write_bytes(upload.getvalue())
                _validate_image(input_path)
                count = crop_tickets.process_image(input_path, args)
                results.append((upload.name, count))
            except (
                OSError,
                ValueError,
                Image.DecompressionBombError,
                crop_tickets.cv2.error,
            ) as error:
                results.append((upload.name, str(error)))

        with zipfile.ZipFile(archive_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for output_path in sorted(output_directory.iterdir()):
                if output_path.is_file():
                    archive.write(output_path, arcname=output_path.name)
        output_count = sum(path.is_file() for path in output_directory.iterdir())

    return archive_buffer.getvalue(), results, output_count


def main() -> None:
    st.set_page_config(page_title="きっぷ画像の自動分割")
    st.title("きっぷスキャン画像の自動分割")
    st.write("スキャン画像からきっぷを検出し、傾きを補正して個別の画像に分けます。")
    st.info(
        "アップロード画像はこの処理のためだけに使い、サーバーの一時領域で処理します。"
        "一時ファイルは処理後に削除されます。ダウンロード用ZIPはこの画面を閉じるか"
        "「処理結果を消去」を押すまで、このセッションのメモリに一時保持されます。"
        "大切な画像は元の場所にも保管してください。自動検出は誤る場合があるため、"
        "ダウンロードした画像を必ず確認してください。"
    )
    st.markdown(
        "[画像の取り扱いについて（プライバシー案内）]"
        "(https://github.com/ArtisanSea/ticket-scan/blob/main/PRIVACY.md)"
    )

    if "upload_epoch" not in st.session_state:
        st.session_state.upload_epoch = 0
    uploads = st.file_uploader(
        "スキャン画像を選択（PNG / TIFF / JPEG、最大5枚・合計100 MB）",
        type=["png", "tif", "tiff", "jpg", "jpeg"],
        accept_multiple_files=True,
        key=f"uploads_{st.session_state.upload_epoch}",
    )

    with st.form("processing_settings"):
        background = st.radio("スキャン時の背景", ["black", "white"], horizontal=True)
        first_column, second_column = st.columns(2)
        with first_column:
            dpi = st.number_input("スキャン解像度（DPI）", min_value=1, max_value=2400, value=600)
            padding = st.number_input("切り抜きの余白（px）", min_value=0, max_value=500, value=15)
            output_format = st.selectbox("保存形式", ["png", "tiff", "jpg"])
        with second_column:
            min_mm = st.number_input("最小辺の長さ（mm）", min_value=1.0, max_value=300.0, value=20.0)
            max_mm = st.number_input("最大辺の長さ（mm）", min_value=1.0, max_value=500.0, value=160.0)
            use_threshold = st.checkbox("二値化の閾値を指定する")
        threshold = st.slider(
            "閾値",
            min_value=0,
            max_value=255,
            value=128,
            disabled=not use_threshold,
        )
        debug = st.checkbox("検出枠の確認画像も含める")
        submitted = st.form_submit_button("画像を処理する", type="primary")

    if submitted:
        st.session_state.pop("processing_results", None)
        st.session_state.pop("archive_data", None)
        st.session_state.pop("output_count", None)
        if not uploads:
            st.error("先にスキャン画像を選択してください。")
        elif min_mm > max_mm:
            st.error("最小辺の長さは最大辺の長さ以下にしてください。")
        else:
            args = argparse.Namespace(
                output=None,
                bg=background,
                dpi=int(dpi),
                padding=int(padding),
                format=output_format,
                min_mm=float(min_mm),
                max_mm=float(max_mm),
                threshold=threshold if use_threshold else None,
                debug=debug,
                allow_large_images=False,
            )
            try:
                archive_data, results, output_count = _process_uploads(uploads, args)
            except ValueError as error:
                st.error(str(error))
            else:
                st.session_state["processing_results"] = results
                st.session_state["archive_data"] = archive_data
                st.session_state["output_count"] = output_count
                st.session_state.upload_epoch += 1
                st.rerun()

    if "processing_results" in st.session_state:
        for filename, result in st.session_state["processing_results"]:
            if isinstance(result, int):
                if result:
                    st.success(f"{filename}: {result}枚のきっぷを検出しました")
                else:
                    st.warning(f"{filename}: きっぷを検出できませんでした。設定を調整してください。")
            else:
                st.error(f"{filename}: {result}")

    if st.session_state.get("output_count", 0):
        st.download_button(
            "処理結果をZIPでダウンロード",
            data=st.session_state["archive_data"],
            file_name="ticket-crops.zip",
            mime="application/zip",
        )
    elif any(
        isinstance(result, int)
        for _, result in st.session_state.get("processing_results", [])
    ):
        st.info("ダウンロードできる画像がありません。設定を調整して再実行してください。")
    if "processing_results" in st.session_state and st.button("処理結果を消去"):
        del st.session_state["processing_results"]
        del st.session_state["archive_data"]
        del st.session_state["output_count"]
        st.rerun()


if __name__ == "__main__":
    main()
