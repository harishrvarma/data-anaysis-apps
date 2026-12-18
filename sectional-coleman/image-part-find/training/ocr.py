import math
import easyocr
from typing import List, Tuple, Dict, Any
from utils import load_config, setup_logger

# Setup logger for OCR
logger = setup_logger("ocr", "ocr.log")

class OCRExtractor:
    """Class to handle text extraction from images using EasyOCR and associate text with modules."""
    
    def __init__(self, languages: List[str] = None):
        if languages is None:
            languages = ["en"]
        logger.info(f"Initializing EasyOCR with languages: {languages}")
        self.reader = easyocr.Reader(languages)

    def extract_text(self, image_input) -> List[Dict[str, Any]]:
        """Extracts text and coordinates from an image.
        
        Args:
            image_input: Either a file path string or a numpy image array.
            
        Returns:
            A list of dicts, each representing a detected text block with keys:
            'text', 'bbox' (format [x_min, y_min, x_max, y_max]), 'confidence'
        """
        import cv2
        import numpy as np

        if isinstance(image_input, str):
            logger.info(f"Running EasyOCR on path: {image_input}")
            img = cv2.imread(image_input)
            if img is None:
                raise FileNotFoundError(f"Failed to read image at: {image_input}")
        else:
            logger.info("Running EasyOCR on image array")
            img = image_input

        # Convert to grayscale if color to ensure 2D array shape for EasyOCR
        if len(img.shape) == 3:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        try:
            results = self.reader.readtext(img)
            ocr_data = []
            
            for box, text, confidence in results:
                # EasyOCR returns bbox as [[x1,y1], [x2,y2], [x3,y3], [x4,y4]]
                # We will convert it to [x_min, y_min, x_max, y_max] format
                xs = [pt[0] for pt in box]
                ys = [pt[1] for pt in box]
                x_min, x_max = int(min(xs)), int(max(xs))
                y_min, y_max = int(min(ys)), int(max(ys))
                
                ocr_data.append({
                    "text": text.strip(),
                    "bbox": [x_min, y_min, x_max, y_max],
                    "confidence": float(confidence)
                })
            
            logger.info(f"Extracted {len(ocr_data)} text blocks.")
            return ocr_data
        except Exception as e:
            logger.error(f"Failed during EasyOCR extraction: {e}")
            raise e

    @staticmethod
    def point_to_box_distance(px: float, py: float, box: List[int]) -> float:
        """Calculates the Euclidean distance from point (px, py) to the closest boundary of box.
        
        If point is inside the box, distance is 0.
        """
        x1, y1, x2, y2 = box
        dx = max(x1 - px, 0.0, px - x2)
        dy = max(y1 - py, 0.0, py - y2)
        return math.sqrt(dx*dx + dy*dy)

    def map_ocr_to_modules(self, detections: List[Dict[str, Any]], ocr_data: List[Dict[str, Any]], distance_threshold: float = 150.0) -> List[Dict[str, Any]]:
        """Maps each extracted text block to the nearest detected furniture module.
        
        Args:
            detections: List of dicts representing YOLO modules (each has 'bbox': [x1, y1, x2, y2]).
            ocr_data: List of dicts representing OCR text blocks.
            distance_threshold: Maximum distance in pixels to associate OCR text with a module.
            
        Returns:
            Updated detections list where each dict has an 'ocr' key containing a list of mapped strings.
        """
        # Initialize 'ocr' key for all detections
        for det in detections:
            det["ocr"] = []

        if not detections:
            logger.warning("No furniture modules detected to map OCR text onto.")
            return detections

        for text_item in ocr_data:
            text = text_item["text"]
            ocr_box = text_item["bbox"]
            
            # Find center of the OCR text bounding box
            px = (ocr_box[0] + ocr_box[2]) / 2.0
            py = (ocr_box[1] + ocr_box[3]) / 2.0
            
            min_dist = float('inf')
            best_det_idx = -1
            
            # Find the closest furniture module box
            for idx, det in enumerate(detections):
                dist = self.point_to_box_distance(px, py, det["bbox"])
                if dist < min_dist:
                    min_dist = dist
                    best_det_idx = idx
            
            # Map the text if it is within the distance threshold
            if best_det_idx != -1 and min_dist <= distance_threshold:
                detections[best_det_idx]["ocr"].append(text)
                logger.debug(f"Mapped text '{text}' to module {detections[best_det_idx]['class']} (distance: {min_dist:.2f}px)")
                
        return detections
