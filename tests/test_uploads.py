"""Tester for opplastningsvalidering (ren logikk, ingen eksterne avhengigheter)."""
import pytest

from app.uploads import (
    ALLOWED_EXTENSIONS,
    MAX_UPLOAD_BYTES,
    UploadError,
    validate_upload_filename,
    validate_upload_size,
)


class TestValidateUploadFilename:
    def test_accepts_supported_extensions(self):
        for ext in ALLOWED_EXTENSIONS:
            assert validate_upload_filename(f"opptak{ext}") == f"opptak{ext}"

    def test_case_insensitive_extension(self):
        assert validate_upload_filename("MØTE.WAV") == "MØTE.WAV"

    def test_rejects_unsupported_extension(self):
        with pytest.raises(UploadError):
            validate_upload_filename("notater.pdf")

    def test_rejects_missing_filename(self):
        for bad in (None, "", "   "):
            with pytest.raises(UploadError):
                validate_upload_filename(bad)

    def test_rejects_path_traversal(self):
        # Skriver kun navnet, ikke stien
        assert validate_upload_filename("../../etc/passwd.wav") == "passwd.wav"
        with pytest.raises(UploadError):
            validate_upload_filename("..")

    def test_strips_windows_paths(self):
        assert validate_upload_filename("C:\\Users\\mote\\opptak.mp3") == "opptak.mp3"

    def test_rejects_file_without_extension(self):
        with pytest.raises(UploadError):
            validate_upload_filename("lydfil")


class TestValidateUploadSize:
    def test_accepts_reasonable_sizes(self):
        validate_upload_size(1024)
        validate_upload_size(MAX_UPLOAD_BYTES)

    def test_accepts_none(self):
        validate_upload_size(None)

    def test_rejects_empty_file(self):
        with pytest.raises(UploadError):
            validate_upload_size(0)

    def test_rejects_oversized_file(self):
        with pytest.raises(UploadError):
            validate_upload_size(MAX_UPLOAD_BYTES + 1)
