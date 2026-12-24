from modules.screen.screenshot import mssScreenshotNP
import modules.misc.settingsManager as settingsManager
from modules.controls.keyboard import keyboard
from modules.controls.sleep import InterruptRequested, is_stopped
import numpy as np
import cv2
import time
import pyautogui as pag
from modules.screen.robloxWindow import RobloxWindowBounds
import os
from modules.misc.modelManager import CoreMLModel, ensure_missing_models, import_coreml
try:
    from PIL import Image
except Exception:
    Image = None

mw, mh = pag.size()

class fieldDriftCompensation():
    def __init__(self, robloxWindow: RobloxWindowBounds):
        self.robloxWindow = robloxWindow
        #double pixel coordinates, double kernel size
        if self.robloxWindow.isRetina:
            self.kernel = cv2.getStructuringElement(cv2.MORPH_RECT,(15,15))
        else:
            self.kernel = cv2.getStructuringElement(cv2.MORPH_RECT,(8,8))
        self._sprinkler_session = None
        self._sprinkler_input_name = None
        self._sprinkler_output_name = None
        self._sprinkler_model_kind = None
        self._sprinkler_input_is_image = False
        self._sprinkler_use_float16 = False
        self._sprinkler_model_failed = False
        self._sprinkler_warning_shown = False
        self._sprinkler_target_read = False
        self._sprinkler_target_label = None
        self._sprinkler_input_size = 736
        self._sprinkler_confidence_threshold = 0.6
        self._sprinkler_nms_threshold = 0.5
        self._sprinkler_label_map = {
            0: "Sprinkler",
            1: "Supreme",
        }
        self._sprinkler_type_map = {
            "basic": "Sprinkler",
            "silver": "Sprinkler",
            "gold": "Sprinkler",
            "golden": "Sprinkler",
            "diamond": "Sprinkler",
            "supreme": "Supreme",
            "saturator": "Supreme",
        }
    
    #imgSRC is a cv2 img
    def getSaturatorInImage(self, imgSRC):
        imgHLS = cv2.cvtColor(imgSRC, cv2.COLOR_BGR2HLS)

        sLow = 250
        sHi = 255
        lLow = 120
        lHi = 200
        hLow = 170/2
        hHi = 220/2

        # Apply thresholds to each channel (H, L, S)
        binary_mask = cv2.inRange(
            imgHLS,
            np.array([hLow, lLow, sLow], dtype=np.uint8),
            np.array([hHi, lHi, sHi], dtype=np.uint8)
            )
        
        binary_mask = cv2.erode(binary_mask, self.kernel, iterations=1)
        contours, _ = cv2.findContours(binary_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        if not contours: return None
        # return the bounding with the largest area
        x, y, w, h = cv2.boundingRect(max(contours, key=cv2.contourArea))
        return (x+w//2, y+h//2)

    def getSaturatorLocation(self):
        screenshot = cv2.cvtColor(
            mssScreenshotNP(
                self.robloxWindow.mx,
                self.robloxWindow.my + 100,
                self.robloxWindow.mw,
                self.robloxWindow.mh - 100,
            ),
            cv2.COLOR_BGRA2BGR,
        )
        saturatorLocation = self.getSaturatorInImage(screenshot)
        if saturatorLocation is None: return None
        x,y = saturatorLocation
        if self.robloxWindow.isRetina:
            x /= 2
            y /= 2
        y += 100
        return (x,y)

    def _warn_sprinkler_model(self, message):
        if self._sprinkler_warning_shown:
            return
        print(f"[field drift compensation] {message}. Falling back to the current drift compensation method.")
        self._sprinkler_warning_shown = True

    def _load_sprinkler_model(self):
        if self._sprinkler_session is not None:
            return True
        if self._sprinkler_model_failed:
            return False

        # The app downloads missing models in the background, so wait for this one if it hasn't arrived yet
        ensure_missing_models(("sprinkler_detection_standard.mlmodelc" if import_coreml() is not None else "sprinkler_detection_standard.onnx",))
        model_path_coreml = settingsManager.getFuzzyAIModelPath("sprinkler_detection_standard.mlmodelc")
        has_coreml = bool(model_path_coreml and os.path.exists(model_path_coreml))
        model_path_onnx = settingsManager.getFuzzyAIModelPath("sprinkler_detection_standard.onnx")
        has_onnx = bool(model_path_onnx and os.path.exists(model_path_onnx))

        if not has_onnx and not has_coreml:
            self._sprinkler_model_failed = True
            self._warn_sprinkler_model("sprinkler_detection_standard.mlmodelc and sprinkler_detection_standard.onnx are missing")
            return False

        coreml = import_coreml() if has_coreml else None
        try:
            if coreml is not None:
                if Image is None:
                    raise RuntimeError("Pillow is not installed")
                self._sprinkler_session = CoreMLModel(model_path_coreml)
                self._sprinkler_model_kind = "coreml"
                self._sprinkler_input_name = "image"
                self._sprinkler_output_name = "var_1445"
                self._sprinkler_input_is_image = True
                self._sprinkler_use_float16 = False
                return True
            if has_onnx:
                from modules.misc import ort_backend
                self._sprinkler_session = ort_backend.read_net(model_path_onnx)
                self._sprinkler_model_kind = "opencv_onnx"
                self._sprinkler_input_name = None
                self._sprinkler_output_name = None
                self._sprinkler_input_is_image = False
                self._sprinkler_use_float16 = False
                self._sprinkler_input_size = 736
                return True
            self._sprinkler_model_failed = True
            self._warn_sprinkler_model("Core ML needs macOS 12.3 or later and no ONNX sprinkler model was found")
            return False
        except Exception as e:
            self._sprinkler_model_failed = True
            self._warn_sprinkler_model(f"could not load sprinkler model ({e})")
            return False

    def _preprocess_sprinkler_image(self, imgSRC):
        size = (self._sprinkler_input_size, self._sprinkler_input_size)
        resized = cv2.resize(imgSRC, size, interpolation=cv2.INTER_LINEAR)
        if self._sprinkler_input_is_image:
            # CoreMLModel accepts BGR/BGRA numpy directly.
            if resized.ndim == 3 and resized.shape[2] == 4:
                return np.ascontiguousarray(resized)
            return cv2.cvtColor(resized, cv2.COLOR_BGR2BGRA)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        dtype = np.float16 if self._sprinkler_use_float16 else np.float32
        out = np.empty((1, 3, rgb.shape[0], rgb.shape[1]), dtype=dtype)
        for c in range(3):
            np.copyto(out[0, c], rgb[:, :, c])
        out /= dtype(255.0)
        return out

    def _postprocess_sprinkler_output(self, output):
        outputs = np.squeeze(output[0])
        if outputs.ndim != 2 or outputs.shape[0] < 5:
            return []

        class_probs = outputs[4:, :]
        confidences = np.max(class_probs, axis=0)
        mask = confidences > self._sprinkler_confidence_threshold
        if not np.any(mask):
            return []

        filtered_confidences = confidences[mask]
        class_ids = np.argmax(class_probs[:, mask], axis=0)
        boxes_data = outputs[:4, mask]
        cx, cy, box_w, box_h = boxes_data
        x1 = cx - box_w / 2.0
        y1 = cy - box_h / 2.0
        boxes = np.stack((x1, y1, box_w, box_h), axis=1)

        indices = cv2.dnn.NMSBoxes(
            boxes.tolist(),
            filtered_confidences.tolist(),
            self._sprinkler_confidence_threshold,
            self._sprinkler_nms_threshold,
        )

        detections = []
        if len(indices) > 0:
            for index in np.array(indices).flatten():
                bx, by, bw, bh = boxes[index]
                detections.append(
                    (
                        (bx, by, bx + bw, by + bh),
                        int(class_ids[index]),
                        float(filtered_confidences[index]),
                    )
                )
        return detections

    def _target_sprinkler_label(self):
        # The correction loop re-detects every 20 ms and loadAllSettings re-reads and re-parses
        # settings.txt + generalsettings.txt (~14 ms), so the type is read once per correction run.
        if self._sprinkler_target_read:
            return self._sprinkler_target_label
        try:
            settings = settingsManager.loadAllSettings()
        except Exception:
            return None
        self._sprinkler_target_read = True
        self._sprinkler_target_label = self._sprinkler_type_map.get(
            str(settings.get("sprinkler_type", "")).strip().lower()
        )
        return self._sprinkler_target_label

    def getSprinklerInImage(self, imgSRC):
        if not self._load_sprinkler_model():
            return None

        try:
            tensor = self._preprocess_sprinkler_image(imgSRC)
            if self._sprinkler_model_kind == "opencv_onnx":
                self._sprinkler_session.setInput(tensor)
                output = [self._sprinkler_session.forward()]
            else:
                prediction = self._sprinkler_session.predict({self._sprinkler_input_name: tensor})
                output = [prediction[self._sprinkler_output_name]]
            detections = self._postprocess_sprinkler_output(output)
        except InterruptRequested:
            raise
        except Exception as e:
            # A failed inference must disable the model, not just skip detections,
            # or run() keeps selecting this locator for the rest of the gather.
            self._sprinkler_model_failed = True
            self._sprinkler_session = None
            self._warn_sprinkler_model(f"sprinkler detection failed ({e})")
            return None

        if not detections:
            return None

        target_label = self._target_sprinkler_label()
        scale_x = imgSRC.shape[1] / float(self._sprinkler_input_size)
        scale_y = imgSRC.shape[0] / float(self._sprinkler_input_size)
        best = None
        best_score = None

        for box, class_id, confidence in detections:
            label = self._sprinkler_label_map.get(class_id)
            if target_label and label != target_label:
                continue

            x1, y1, x2, y2 = box
            center_x = ((x1 + x2) / 2.0) * scale_x
            center_y = ((y1 + y2) / 2.0) * scale_y
            score = confidence

            if best is None or score > best_score:
                best = (center_x, center_y)
                best_score = score

        if best is None and target_label:
            for box, _class_id, confidence in detections:
                x1, y1, x2, y2 = box
                center_x = ((x1 + x2) / 2.0) * scale_x
                center_y = ((y1 + y2) / 2.0) * scale_y
                if best is None or confidence > best_score:
                    best = (center_x, center_y)
                    best_score = confidence

        return best

    def getSprinklerLocation(self):
        if self._sprinkler_model_failed:
            return self.getSaturatorLocation()
        from modules.misc import ort_backend
        ort_backend.wait_turn(self._sprinkler_session)
        screenshot = cv2.cvtColor(
            mssScreenshotNP(
                self.robloxWindow.mx,
                self.robloxWindow.my + 100,
                self.robloxWindow.mw,
                self.robloxWindow.mh - 100,
            ),
            cv2.COLOR_BGRA2BGR,
        )
        sprinklerLocation = self.getSprinklerInImage(screenshot)
        if self._sprinkler_model_failed:
            # Loaded model failed during inference: use saturator detection now,
            # matching the warning's fallback promise for this and later iterations.
            return self.getSaturatorLocation()
        if sprinklerLocation is None:
            return None
        x, y = sprinklerLocation
        if self.robloxWindow.isRetina:
            x /= 2
            y /= 2
        y += 100
        return (x, y)
        
    def press(self, k,t):
        try:
            keyboard.keyDown(k, False)
            time.sleep(t)
        finally:
            keyboard.keyUp(k, False)
        
    @staticmethod
    def correctionBudget(fieldDimensions):
        """Return the maximum correction time and 0.2s correction steps.

        Field dimensions are the center-to-edge travel times used by the
        field-start positioning code (milliseconds at the reference speed).
        Keeping the correction below the narrow axis prevents a bad detection
        from walking all the way across a small field.
        """
        default_seconds = 1.6
        try:
            narrow_axis = min(float(value) for value in fieldDimensions if float(value) > 0)
        except (TypeError, ValueError):
            narrow_axis = 0
        if narrow_axis <= 0:
            return default_seconds, 8
        max_seconds = round(max(0.2, min(default_seconds, narrow_axis / 1000 * 0.8)), 2)
        return max_seconds, max(1, round(max_seconds / 0.2))

    def slowFieldDriftCompensation(self, initialSaturatorLocation, locator=None, fieldDimensions=None):
        winUp, winDown = self.robloxWindow.mh/2.14, self.robloxWindow.mh/1.88
        winLeft, winRight = self.robloxWindow.mw/2.14, self.robloxWindow.mw/1.88
        saturatorLocation = initialSaturatorLocation
        locator = locator or self.getSaturatorLocation
        _, correction_steps = self.correctionBudget(fieldDimensions)
        for step in range(correction_steps):
            if is_stopped(): break #a stop must not keep pressing movement keys
            if saturatorLocation is None: break #cant find saturator
            x,y = saturatorLocation
            if x >= winLeft and x <= winRight and y >= winUp and y <= winDown: 
                break
            if x < winLeft:
                self.press("a",0.2)
            elif x > winRight:
                self.press("d",0.2)
            if y < winUp:
                self.press("w",0.2)
            elif y > winDown:
                self.press("s",0.2)

            if step + 1 < correction_steps:
                saturatorLocation = locator()

    #natro's field drift compensation
    #works well with fast detection times (<0.2s)
    def fastFieldDriftCompensation(self, initialSaturatorLocation, locator=None, fieldDimensions=None):
        
        winUp, winDown = self.robloxWindow.mh/2.14, self.robloxWindow.mh/1.88
        winLeft, winRight = self.robloxWindow.mw/2.14, self.robloxWindow.mw/1.88
        hmove, vmove = "", ""
        locator = locator or self.getSaturatorLocation
        max_seconds, _ = self.correctionBudget(fieldDimensions)
        if initialSaturatorLocation:
            x,y = initialSaturatorLocation

            #move towards saturator
            if x >= winLeft and x <= winRight and y >= winUp and y <= winDown: 
                return
            try:
                if x < winLeft:
                    keyboard.keyDown("a", False)
                    hmove = "a"
                elif x > winRight:
                    keyboard.keyDown("d", False)
                    hmove = "d"
                if y < winUp:
                    keyboard.keyDown("w", False)
                    vmove = "w"
                elif y > winDown:
                    keyboard.keyDown("s", False)
                    vmove = "s"

                deadline = time.monotonic() + max_seconds
                while hmove or vmove:
                    if is_stopped():
                        return
                    #check if reached saturator
                    if (hmove == "a" and x >= winLeft) or (hmove == "d" and x <= winRight):
                        keyboard.keyUp(hmove, False)
                        hmove = ""
                    
                    if (vmove == "w" and y >= winUp) or (vmove == "s" and y <= winDown):
                        keyboard.keyUp(vmove, False)
                        vmove = ""
                
                    time.sleep(0.02)
                    #taking too long, just give up
                    if time.monotonic() >= deadline:
                        print("give up")
                        keyboard.releaseMovement()
                        break
                    saturatorLocation = locator()
                    if saturatorLocation is not None:
                        x,y = saturatorLocation

                    else: #cant find saturator, pause
                        keyboard.releaseMovement()
                        #try to find saturator
                        for _ in range(10):
                            time.sleep(0.02)
                            if is_stopped():
                                return
                            saturatorLocation = locator()
                            if saturatorLocation:
                                #move towards saturator
                                if hmove:
                                    keyboard.keyDown(hmove)
                                if vmove:
                                    keyboard.keyDown(vmove)
                                x,y = saturatorLocation
                                break
                        else: #still cant find it, give up
                            return
            finally:
                keyboard.releaseMovement()
                
    def run(self, fieldDimensions=None):
        try:
            settings = settingsManager.loadAllSettings()
        except Exception:
            settings = {}
        # This run already has the settings, so resolve the sprinkler type here once instead of
        # letting every detection frame re-read the files.
        self._sprinkler_target_read = True
        self._sprinkler_target_label = self._sprinkler_type_map.get(
            str(settings.get("sprinkler_type", "")).strip().lower()
        )

        use_sprinkler_model = bool(settings.get("use_sprinkler_model_for_drift_compensation", False))
        if use_sprinkler_model and self._load_sprinkler_model():
            locator = self.getSprinklerLocation
        else:
            locator = self.getSaturatorLocation

        #calculate how fast it takes to get the saturator and determine if the fast or slow version should be used
        st = time.time()
        saturatorLocation = locator()
        timing = time.time()-st
        # The fast version holds the keys while it waits for the next frame, so a low frame cap needs the slow one too.
        if locator == self.getSprinklerLocation:
            timing = max(timing, getattr(self._sprinkler_session, "interval", 0))
        if timing > 0.25:
            self.slowFieldDriftCompensation(saturatorLocation, locator, fieldDimensions)
        else:
            self.fastFieldDriftCompensation(saturatorLocation, locator, fieldDimensions)
