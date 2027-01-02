import hashlib
import os
import platform
import shutil
import subprocess
from contextlib import ExitStack, contextmanager
import tempfile
import threading
import time
import uuid
import zipfile

import requests
from modules.controls.sleep import pause_hang_watchdog
from modules.logging import terminal
from modules.misc.macro_profile import fileLock


MODELS_API_URL = "https://api.github.com/repos/Fuzzy-Team/fuzzymacroaimodels/contents"
MODELS_ZIP_URL = "https://github.com/Fuzzy-Team/fuzzymacroaimodels/archive/refs/heads/main.zip"
MODEL_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data", "models"))
COREML_MODELS = (
    "token_detection_standard.mlmodelc",
    "bloom_detection_standard.mlmodelc",
    "bloom_detection_light.mlmodelc",
    "bloom_detection_mini.mlmodelc",
    "sprinkler_detection_standard.mlmodelc",
    "bubble_detection.mlmodelc",
)
ONNX_MODELS = (
    "token_detection_standard.onnx",
    "sprinkler_detection_standard.onnx",
    "bloom_detection_standard.onnx",
    "bloom_detection_light.onnx",
    "bloom_detection_mini.onnx",
    "bubble_detection.onnx",
)
VICIOUS_MODEL = "vicious_bee.onnx"
# Text reading where Apple Vision isn't used (modules/screen/onnx_ocr.py)
TEXT_MODELS = ("text_detection.onnx", "text_recognition.onnx")
# Models removed from the model repo. Deleted outright if still on disk.
RETIRED_MODELS = (
    "token_detection.mlmodelc",
    "token_detection_eco.mlmodelc",
    "loot_detection.mlmodelc",
    "loot_detection_eco.mlmodelc",
    "sprinkler.mlmodelc",
    "sprinkler.onnx",
    "vic_detection.mlmodelc",
    "token_detection_small.mlmodelc",
    "token_detection_mini.mlmodelc",
    "loot_detection_small.mlmodelc",
    "loot_detection_mini.mlmodelc",
)
# Files macOS adds to folders it has opened; never part of a model.
MACOS_METADATA_FILES = {".DS_Store"}
DOWNLOAD_LOCK_NAME = ".download.lock"


def _macos_version():
    version = platform.mac_ver()[0]
    parts = []
    for part in version.split("."):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(0)
    while len(parts) < 2:
        parts.append(0)
    return tuple(parts[:2])


# Reading a Core ML output array needs MLMultiArray.getBytesWithHandler, added in macOS 12.3.
# Older systems use the ONNX models. So do Intel Macs: Core ML's GPU path can abort the whole process
# there (an MPSGraph assert) and its CPU path can segfault (in libBNNS), neither of which Python can catch.
COREML_MIN_MACOS = (12, 3)

_coreml = False  # not imported yet
_coreml_lock = threading.Lock()


def _intel_mac():
    # Python under Rosetta also reports x86_64, so ask the hardware.
    if platform.machine() != "x86_64":
        return False
    try:
        result = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True)
    except OSError:
        return True  # ONNX runs on either kind of Mac
    return result.stdout.strip() != "1"


def import_coreml():
    """Return the PyObjC CoreML module, or None where Core ML isn't used (Intel Macs and before macOS 12.3) or it
    fails to load."""
    global _coreml
    with _coreml_lock:
        if _coreml is not False:
            return _coreml
        _coreml = None
        if _macos_version() < COREML_MIN_MACOS or _intel_mac():
            return None
        try:
            import CoreML
            _coreml = CoreML
        except Exception as exc:
            terminal.warn(f"Could not load Core ML, so Core ML models are unavailable: {exc}", "models")
        return _coreml


class CoreMLModel:
    """Runs a compiled .mlmodelc through the system Core ML framework.

    predict({input_name: PIL image}) returns {output_name: numpy array}, matching what
    coremltools did, so the macro doesn't need coremltools (and its sympy dependency).
    """

    def __init__(self, path):
        import Foundation
        coreml = import_coreml()
        if coreml is None:
            raise RuntimeError("Core ML needs an Apple Silicon Mac on macOS 12.3 or later")
        config = coreml.MLModelConfiguration.alloc().init()
        config.setComputeUnits_(coreml.MLComputeUnitsAll)
        url = Foundation.NSURL.fileURLWithPath_(str(path))
        model, error = coreml.MLModel.modelWithContentsOfURL_configuration_error_(url, config, None)
        if model is None:
            raise RuntimeError(f"Core ML could not load {path}: {error}")
        self._coreml = coreml
        self._model = model

    def _pixelBuffer(self, image):
        import numpy as np
        import Quartz
        # Prefer a BGRA/BGR numpy frame from the capture path; PIL is still accepted for callers
        # that have not switched over.
        if hasattr(image, "convert"):
            bgr = np.asarray(image.convert("RGB"), dtype=np.uint8)[..., ::-1]
            bgra = None
        else:
            arr = np.asarray(image)
            if arr.ndim != 3 or arr.shape[2] not in (3, 4):
                raise TypeError("Core ML pixel input must be a PIL image or HxWx3/4 numpy array")
            if arr.shape[2] == 4:
                bgra = np.ascontiguousarray(arr, dtype=np.uint8)
                bgr = None
            else:
                bgr = np.ascontiguousarray(arr, dtype=np.uint8)
                bgra = None
        height, width = (bgra if bgra is not None else bgr).shape[:2]
        status, buffer = Quartz.CVPixelBufferCreate(None, width, height, Quartz.kCVPixelFormatType_32BGRA, None, None)
        if status != 0:
            raise RuntimeError(f"Could not create a {width}x{height} pixel buffer ({status})")
        Quartz.CVPixelBufferLockBaseAddress(buffer, 0)
        try:
            rowBytes = Quartz.CVPixelBufferGetBytesPerRow(buffer)
            raw = Quartz.CVPixelBufferGetBaseAddress(buffer).as_buffer(rowBytes * height)
            pixels = np.frombuffer(raw, dtype=np.uint8).reshape(height, rowBytes)[:, :width * 4].reshape(height, width, 4)
            if bgra is not None:
                pixels[:] = bgra
            else:
                pixels[..., :3] = bgr
            pixels[..., 3] = 255
        finally:
            Quartz.CVPixelBufferUnlockBaseAddress(buffer, 0)
        return buffer

    def predict(self, inputs):
        # The scanner calls this from a worker thread that has no autorelease pool, so every
        # call leaked its pixel buffers and results (about 1.5 MB per call) until the pool existed.
        import objc
        with objc.autorelease_pool():
            return self._predict(inputs)

    def _predict(self, inputs):
        import numpy as np
        dtypes = {
            self._coreml.MLMultiArrayDataTypeFloat32: np.float32,
            self._coreml.MLMultiArrayDataTypeFloat16: np.float16,
            self._coreml.MLMultiArrayDataTypeDouble: np.float64,
            self._coreml.MLMultiArrayDataTypeInt32: np.int32,
        }
        features = {
            name: self._coreml.MLFeatureValue.featureValueWithPixelBuffer_(self._pixelBuffer(image))
            for name, image in inputs.items()
        }
        provider, error = self._coreml.MLDictionaryFeatureProvider.alloc().initWithDictionary_error_(features, None)
        result, error = self._model.predictionFromFeatures_error_(provider, None)
        if result is None:
            raise RuntimeError(f"Core ML prediction failed: {error}")
        outputs = {}
        for name in result.featureNames():
            array = result.featureValueForName_(name).multiArrayValue()
            if array is None:
                continue
            dtype = dtypes[array.dataType()]
            shape = tuple(int(s) for s in array.shape())
            strides = tuple(int(s) * np.dtype(dtype).itemsize for s in array.strides())

            def copyOut(pointer, _strides, name=name, dtype=dtype, shape=shape, strides=strides):
                flat = np.frombuffer(pointer, dtype=dtype)
                outputs[name] = np.lib.stride_tricks.as_strided(flat, shape=shape, strides=strides).copy()

            array.getBytesWithHandler_(copyOut)
        return outputs


def onnx_text_reading():
    """True where text is read with TEXT_MODELS: onnxruntime is installed and Apple Vision (ocrmac)
    can't be used. Checked without importing either."""
    import importlib.util
    # ocr.py only uses ocrmac from macOS 11 (10.16 to Python 3.8), so a copy left on 10.15 doesn't count
    macVersion = tuple(int(part) for part in platform.mac_ver()[0].split(".")[:2] if part.isdigit())
    if macVersion >= (10, 16) and importlib.util.find_spec("ocrmac") is not None:
        return False
    return importlib.util.find_spec("onnxruntime") is not None


def _supported_model_names():
    # Core ML is the native model format on supported macOS versions. Download
    # ONNX only as the cross-platform fallback; fetching both makes startup
    # repeatedly restore ONNX models that the Core ML runtime later removes. If Core ML
    # can't load (an old venv without pyobjc-framework-CoreML), keep the ONNX models.
    textModels = TEXT_MODELS if onnx_text_reading() else ()
    if import_coreml() is not None:
        return COREML_MODELS + (VICIOUS_MODEL,) + textModels
    return ONNX_MODELS + (VICIOUS_MODEL,) + textModels


def _delete_path(path):
    try:
        if os.path.islink(path):
            terminal.info(f"Kept symlink {path}", "models")
            return False
        if os.path.isdir(path):
            for name in os.listdir(path):
                _delete_path(os.path.join(path, name))
            if os.listdir(path):
                return False
            os.rmdir(path)
        elif os.path.isfile(path):
            if path.lower().endswith(".pt"):
                terminal.info(f"Kept .pt file {path}", "models")
                return False
            os.remove(path)
        else:
            return False
        return True
    except Exception as exc:
        terminal.warn(f"Could not delete obsolete model {path}: {exc}", "models")
        return False


def _download_lock():
    """Held while a model is added, replaced or removed. The app downloads missing models in the
    background while the macro may fetch one it needs right away, so the two take turns."""
    os.makedirs(MODEL_DIR, exist_ok=True)
    return fileLock(os.path.join(MODEL_DIR, DOWNLOAD_LOCK_NAME))


def cleanup_unused_models():
    """Remove every local model not used by this release on this platform."""
    if os.path.islink(MODEL_DIR):
        terminal.info(f"Skipping cleanup through symlinked model folder {MODEL_DIR}", "models")
        return []
    supported = set(_supported_model_names())
    deleted = []
    # Another process's download is a temporary folder here until it finishes, so hold the lock.
    with _download_lock():
        for name in RETIRED_MODELS:
            path = os.path.join(MODEL_DIR, name)
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path)
                elif os.path.lexists(path):
                    os.remove(path)
                else:
                    continue
                deleted.append(name)
            except OSError as exc:
                terminal.warn(f"Could not delete retired model {path}: {exc}", "models")
        try:
            entries = list(os.scandir(MODEL_DIR))
        except OSError as exc:
            terminal.warn(f"Could not list model folder: {exc}", "models")
            return []
        for entry in entries:
            if entry.name not in supported and entry.name != DOWNLOAD_LOCK_NAME and _delete_path(entry.path):
                deleted.append(entry.name)
    deleted_models = [name for name in deleted if not _is_macos_metadata(name)]
    if deleted_models:
        terminal.info(f"Deleted unused models: {', '.join(deleted_models)}", "models")
    return deleted


def isLocked(path, tries=1):
    """Whether the user has no permission to open a model that is there. An antivirus can also hold a new file for a
    moment, so try more than once before replacing it."""
    for attempt in range(tries):
        if attempt:
            time.sleep(0.5)
        try:
            if not os.path.isdir(path):
                with open(path, "rb"):
                    pass
            return False
        except PermissionError:
            continue
        except OSError:
            return False
    return True


def _installed(path):
    return os.path.exists(path) and not isLocked(path, tries=1 if path in _lockedForGood else 3)


class ModelLocked(Exception):
    """A model can't be opened, and the user isn't allowed to replace it either."""


_lockedForGood = {}  # path: what the user has to do, so the same model isn't downloaded for nothing at every gather


def _replaceModel(new, destination):
    """Move a complete download into place. A model that still opens is kept when that fails."""
    try:
        if os.path.isdir(destination):
            shutil.rmtree(destination)
        elif os.path.isdir(new) and os.path.exists(destination):
            os.remove(destination)
        os.replace(new, destination)
    except PermissionError:
        if not os.path.exists(destination) or not isLocked(destination, tries=3):
            raise
        # Windows can allow deleting a locked file without allowing to replace it
        try:
            os.remove(destination)
        except PermissionError as exc:
            reason = (f"{os.path.basename(destination)} can't be opened or replaced. Delete it from {MODEL_DIR} "
                      "as administrator, then start the macro normally.")
            _lockedForGood[destination] = reason
            terminal.warn(f"{reason} ({exc})", "models")
            raise ModelLocked(reason) from exc
        os.replace(new, destination)
    _lockedForGood.pop(destination, None)


def _checkReplaceable(path):
    if os.path.exists(path) and path in _lockedForGood:
        raise ModelLocked(_lockedForGood[path])


def _git_blob_sha(path):
    """Return the Git blob SHA-1 that GitHub reports for the file at ``path``."""
    # Kept separate from update.py, which is replaced from main mid-update.
    digest = hashlib.sha1()
    size = os.path.getsize(path)
    digest.update(f"blob {size}\0".encode("utf-8"))
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_macos_metadata(filename):
    return filename in MACOS_METADATA_FILES or filename.startswith("._")


def _github_get(url, timeout=20):
    response = requests.get(
        url,
        timeout=timeout,
        headers={
            "Accept": "application/vnd.github.v3+json",
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )
    response.raise_for_status()
    return response.json()


def _remote_tree(api_url):
    entries = _github_get(api_url)
    if isinstance(entries, dict):
        entries = [entries]
    files = []
    for entry in entries:
        entry_type = entry.get("type")
        if entry_type == "file":
            files.append(entry)
        elif entry_type == "dir":
            files.extend(_remote_tree(entry["url"]))
    return files


def _local_matches_remote(local_root, remote_files, remote_root_path):
    if not remote_files or not os.path.exists(local_root):
        return False
    if len(remote_files) == 1 and remote_files[0].get("path") == remote_root_path:
        return (os.path.isfile(local_root) and not os.path.islink(local_root)
                and _git_blob_sha(local_root) == remote_files[0].get("sha"))
    if not os.path.isdir(local_root) or os.path.islink(local_root):
        return False
    expected_paths = set()
    for remote_file in remote_files:
        rel_path = os.path.relpath(remote_file["path"], remote_root_path)
        expected_paths.add(rel_path)
        local_path = os.path.join(local_root, rel_path)
        if not os.path.isfile(local_path) or os.path.islink(local_path):
            return False
        if _git_blob_sha(local_path) != remote_file.get("sha"):
            return False
    for root, dirs, files in os.walk(local_root):
        if any(os.path.islink(os.path.join(root, name)) for name in dirs):
            return False
        for filename in files:
            path = os.path.relpath(os.path.join(root, filename), local_root)
            if path not in expected_paths and not _is_macos_metadata(filename):
                return False
    return True


# Tries in a row that add nothing before a download gives up. They are 1, 2, 4 and 8 seconds apart.
DOWNLOAD_TRIES = 5


def _download_file(url, destination):
    """Download url to destination. A dropped connection continues from the bytes already saved."""
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    furthest = failures = 0
    with open(destination, "wb") as fh:
        while True:
            try:
                _continue_download(url, fh)
                return
            except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
                if fh.tell() > furthest:
                    furthest = fh.tell()
                    failures = 0
                else:
                    failures += 1
                if failures == DOWNLOAD_TRIES:
                    raise
                time.sleep(2 ** max(failures - 1, 0))


def _continue_download(url, fh):
    # Uncompressed, so the saved size is also the position in the remote file.
    headers = {"Accept-Encoding": "identity"}
    if fh.tell():
        headers["Range"] = f"bytes={fh.tell()}-"
    with requests.get(url, timeout=60, stream=True, headers=headers) as response:
        response.raise_for_status()
        if response.status_code != 206:
            # The whole file is coming, not the rest of it.
            fh.seek(0)
            fh.truncate()
        size = response.headers.get("Content-Length")
        end = fh.tell() + int(size) if size else None
        # A connection that drops loses the chunk it was in, so keep them small.
        for chunk in response.iter_content(chunk_size=1024 * 16):
            fh.write(chunk)
    if end is not None and fh.tell() < end:
        # Older urllib3 versions end a cut-off download without an error.
        raise requests.ConnectionError(f"The connection closed after {fh.tell()} of {end} bytes")


def _tempFolder(destination):
    """A new folder beside destination, with the same permissions. On Windows, tempfile.mkdtemp (Python 3.12.4 and
    newer) gives access only to administrators and the owner, which a file moved out of it keeps. For a macro run as
    administrator the owner is the administrators group too, so a normal run couldn't open the model."""
    path = os.path.join(os.path.dirname(destination), "fuzzy-model-" + uuid.uuid4().hex)
    os.mkdir(path)
    return path


def _download_remote_tree(remote_files, remote_root_path, destination_root):
    tmp_root = _tempFolder(destination_root)
    try:
        if len(remote_files) == 1 and remote_files[0].get("path") == remote_root_path:
            tmp_file = os.path.join(tmp_root, remote_root_path)
            _download_file(remote_files[0]["download_url"], tmp_file)
            if not _local_matches_remote(tmp_file, remote_files, remote_root_path):
                raise ValueError(f"Downloaded model failed hash check: {remote_root_path}")
            _replaceModel(tmp_file, destination_root)
            shutil.rmtree(tmp_root, ignore_errors=True)
            return
        for remote_file in remote_files:
            rel_path = os.path.relpath(remote_file["path"], remote_root_path)
            _download_file(remote_file["download_url"], os.path.join(tmp_root, rel_path))
        if not _local_matches_remote(tmp_root, remote_files, remote_root_path):
            raise ValueError(f"Downloaded model failed hash check: {remote_root_path}")
        _replaceModel(tmp_root, destination_root)
    except Exception:
        shutil.rmtree(tmp_root, ignore_errors=True)
        raise


@contextmanager
def _open_repo_zip():
    # Shutdown can interrupt a daemon download before a Python cleanup handler runs.
    with tempfile.TemporaryFile(prefix="fuzzy-models-repo-") as data:
        with requests.get(MODELS_ZIP_URL, timeout=90, stream=True) as response:
            response.raise_for_status()
            for chunk in response.iter_content(chunk_size=1024 * 256):
                if chunk:
                    data.write(chunk)
        data.seek(0)
        with zipfile.ZipFile(data) as archive:
            yield archive


@contextmanager
def _repo_zip_cache():
    archive = None

    def get_archive():
        nonlocal archive
        if archive is not None:
            return archive
        archive = stack.enter_context(_open_repo_zip())
        return archive

    with ExitStack() as stack:
        yield get_archive


def _extract_model_from_archive(archive, model_name, destination_root):
    tmp_root = _tempFolder(destination_root)
    try:
        package_tmp = os.path.join(tmp_root, model_name)
        for member in archive.infolist():
            if member.is_dir():
                continue
            parts = member.filename.split("/")
            if len(parts) < 2 or parts[1] != model_name:
                continue
            if (len(parts) == 2) != model_name.endswith(".onnx"):
                continue
            # Zip member paths always use '/', even when extracting on Windows.
            if any(p in {"", ".", ".."} or "\\" in p or ":" in p for p in parts):
                raise ValueError(f"Unsafe model archive path: {member.filename}")
            target = os.path.join(tmp_root, *parts[1:])
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with archive.open(member) as src, open(target, "xb") as dst:
                shutil.copyfileobj(src, dst)
        if not os.path.exists(package_tmp):
            raise FileNotFoundError(f"{model_name} was not found in the model repository zip.")
        _replaceModel(package_tmp, destination_root)
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def ensure_supported_models():
    os.makedirs(MODEL_DIR, exist_ok=True)
    downloaded = []
    skipped = []
    with _repo_zip_cache() as get_repo_zip:
        for model_name in _supported_model_names():
            api_url = f"{MODELS_API_URL}/{model_name}"
            local_path = os.path.join(MODEL_DIR, model_name)
            with _download_lock():
                try:
                    remote_files = _remote_tree(api_url)
                    if _local_matches_remote(local_path, remote_files, model_name):
                        skipped.append(model_name)
                        continue
                    terminal.info(f"Downloading {model_name}...", "models")
                    _download_remote_tree(remote_files, model_name, local_path)
                    downloaded.append(model_name)
                except Exception as exc:
                    if os.path.exists(local_path):
                        terminal.warn(f"Could not check {model_name} for an update, using the installed one: {exc}", "models")
                        skipped.append(model_name)
                        continue
                    terminal.info(f"Downloading {model_name} from repository zip...", "models")
                    _extract_model_from_archive(get_repo_zip(), model_name, local_path)
                    downloaded.append(model_name)
    if downloaded:
        terminal.info(f"Downloaded/updated: {', '.join(downloaded)}", "models")
    elif skipped:
        terminal.info("Models are up to date", "models")
    cleanup_unused_models()
    return {"downloaded": downloaded, "skipped": skipped, "model_dir": MODEL_DIR}


# (models finished, models to download) while a download runs, else None. The GUI polls this
# to fill its progress bar, so the download thread never has to call into the GUI.
download_progress = None


@contextmanager
def _model_download_progress(total):
    global download_progress

    def update(completed, message):
        global download_progress
        download_progress = (completed, total)
        terminal.progress(completed, total, f"{completed}/{total} {message}", "models")

    try:
        yield update
    finally:
        download_progress = None
        terminal.endProgress("models")


def ensure_missing_supported_models():
    os.makedirs(MODEL_DIR, exist_ok=True)
    downloaded = []
    failures = {}
    model_names = _supported_model_names()
    skipped = [name for name in model_names if _installed(os.path.join(MODEL_DIR, name))]
    missing = [name for name in model_names if name not in skipped]
    with _model_download_progress(len(missing)) as progress, _repo_zip_cache() as get_repo_zip:
        for index, model_name in enumerate(missing):
            local_path = os.path.join(MODEL_DIR, model_name)
            progress(index, f"Downloading {model_name}...")
            with _download_lock():
                if _installed(local_path):
                    skipped.append(model_name)  # the macro fetched it first
                else:
                    try:
                        _checkReplaceable(local_path)
                        try:
                            remote_files = _remote_tree(f"{MODELS_API_URL}/{model_name}")
                            _download_remote_tree(remote_files, model_name, local_path)
                        except ModelLocked:
                            raise
                        except Exception:
                            progress(index, f"Downloading {model_name} from repository zip...")
                            _extract_model_from_archive(get_repo_zip(), model_name, local_path)
                        downloaded.append(model_name)
                    except ModelLocked as exc:
                        failures[model_name] = str(exc)
            progress(index + 1, "Models downloaded" if index + 1 == len(missing) else f"Downloaded {model_name}")
    cleanup_unused_models()
    return {"downloaded": downloaded, "skipped": skipped, "failures": failures, "model_dir": MODEL_DIR}


def ensure_missing_models(model_names):
    os.makedirs(MODEL_DIR, exist_ok=True)
    downloaded = []
    skipped = []
    missing_remote = []
    failures = {}
    with _repo_zip_cache() as get_repo_zip:
        for model_name in model_names:
            if model_name not in set(COREML_MODELS).union(ONNX_MODELS, (VICIOUS_MODEL,), TEXT_MODELS):
                failures[model_name] = "unknown model name"
                continue
            local_path = os.path.join(MODEL_DIR, model_name)
            if _installed(local_path):
                skipped.append(model_name)
                continue
            # a large download on a slow connection can take minutes, as can waiting for the app's own download
            pause_hang_watchdog()
            try:
                with _download_lock():
                    if _installed(local_path):
                        skipped.append(model_name)  # the app's background download just finished it
                        continue
                    try:
                        _checkReplaceable(local_path)
                        remote_files = _remote_tree(f"{MODELS_API_URL}/{model_name}")
                        terminal.info(f"Downloading missing {model_name}...", "models")
                        _download_remote_tree(remote_files, model_name, local_path)
                        downloaded.append(model_name)
                    except ModelLocked as exc:
                        failures[model_name] = str(exc)
                    except Exception as exc:
                        terminal.warn(f"Remote check failed for {model_name}: {exc}", "models")
                        try:
                            terminal.info(f"Checking repository zip for {model_name}...", "models")
                            _extract_model_from_archive(get_repo_zip(), model_name, local_path)
                            downloaded.append(model_name)
                        except ModelLocked as locked:
                            failures[model_name] = str(locked)
                        except Exception as zip_exc:
                            missing_remote.append(model_name)
                            failures[model_name] = (
                                f"direct download failed: {exc}; repository zip fallback failed: {zip_exc}"
                            )
            except OSError as exc:
                # without the lock another process may be mid-download, so don't download
                failures[model_name] = f"could not lock the model folder: {exc}"

    # Callers can explicitly request the ONNX fallback on macOS.  Do not run
    # the platform cleanup here, as it would delete that fallback before the
    # caller has a chance to load it.
    return {
        "downloaded": downloaded,
        "skipped": skipped,
        "missing_remote": missing_remote,
        "failures": failures,
        "model_dir": MODEL_DIR,
    }
