import os
import cv2
import numpy as np
from ultralytics import YOLO
from utils import load_config, setup_logger, get_project_root, read_image
from ocr import OCRExtractor
from export_json import save_to_json

# Setup logger for detection
logger = setup_logger("detect", "detect.log")

class SectionalDetector:
    """Class to handle YOLOv11 inference, OCR mapping, and visual drawing."""
    
    def __init__(self, config_path: str = None):
        self.project_root = get_project_root()
        self.config = load_config(config_path)
        
        # Load YOLO model
        model_name = "best.pt"
        self.model_path = os.path.join(self.project_root, self.config["model_path"], model_name)
        
        if not os.path.exists(self.model_path):
            logger.warning(f"Trained model '{model_name}' not found at: {self.model_path}. Falling back to default yolo11n.pt")
            self.model_path = "yolo11n.pt"
            
        logger.info(f"Loading YOLOv11 model from: {self.model_path}")
        self.model = YOLO(self.model_path)
        
        # Initialize OCR reader
        self.ocr_extractor = OCRExtractor(self.config.get("ocr_languages", ["en"]))
        
    def detect_and_ocr(self, image_path: str, save_output: bool = True) -> dict:
        """Runs the detection and OCR pipelines on a single image.
        
        Args:
            image_path: Absolute or relative path to the drawing image.
            save_output: Whether to write the annotated image and JSON to disk.
        """
        logger.info(f"Starting processing for image: {image_path}")
        if not os.path.exists(image_path):
            raise FileNotFoundError(f"Image file not found at: {image_path}")
            
        # 1. Run YOLOv11 object detection
        conf_thresh = self.config.get("confidence_threshold", 0.25)
        iou_thresh = self.config.get("iou_threshold", 0.45)
        
        logger.info("Running YOLO detector...")
        results = self.model(
            image_path, 
            conf=conf_thresh, 
            iou=iou_thresh,
            device=self.config.get("device", "cpu")
        )
        
        detections = []
        if len(results) > 0:
            result = results[0]
            boxes = result.boxes
            names = result.names
            
            for box in boxes:
                # Get coords, class index, confidence
                x1, y1, x2, y2 = box.xyxy[0].tolist()
                cls_idx = int(box.cls[0])
                conf = float(box.conf[0])
                
                # Retrieve class label from model names (if custom) or config fallback
                cls_name = names.get(cls_idx, self.config["classes"][cls_idx] if cls_idx < len(self.config["classes"]) else f"Class_{cls_idx}")
                
                detections.append({
                    "class": cls_name,
                    "confidence": round(conf, 4),
                    "bbox": [int(x1), int(y1), int(x2), int(y2)]
                })
                
        logger.info(f"YOLO detected {len(detections)} furniture modules.")
        
        # 2. Run OCR Extraction
        ocr_data = self.ocr_extractor.extract_text(image_path)
        
        # 3. Associate OCR labels to nearest modules
        mapped_detections = self.ocr_extractor.map_ocr_to_modules(detections, ocr_data)
        
        # Package image output structure
        filename = os.path.basename(image_path)
        output_data = {
            "image": filename,
            "modules": mapped_detections
        }
        
        # 4. Save visualization and JSON
        if save_output:
            out_dir = os.path.join(self.project_root, self.config["output_path"])
            os.makedirs(out_dir, exist_ok=True)
            
            # Save JSON file
            json_filename = os.path.splitext(filename)[0] + ".json"
            json_path = os.path.join(out_dir, json_filename)
            save_to_json(output_data, json_path)
            
            # Draw annotation bounding boxes and label overlay
            self.draw_and_save_annotations(image_path, mapped_detections, out_dir)
            
        return output_data

    def draw_and_save_annotations(self, image_path: str, detections: list, output_dir: str):
        """Draws bounding boxes, labels, confidence, and associated OCR terms on the image."""
        try:
            img = read_image(image_path)
        except Exception as e:
            logger.error(f"Cannot read image to draw annotations: {image_path}. Error: {e}")
            return
            
        # Draw each module box
        for det in detections:
            x1, y1, x2, y2 = det["bbox"]
            cls_name = det["class"]
            conf = det["confidence"]
            ocr_list = det["ocr"]
            
            # Bounding box color (Cyan/Blue)
            color = (255, 120, 0) # BGR
            cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
            
            # Overlay class name + confidence
            label = f"{cls_name} ({conf:.2f})"
            font = cv2.FONT_HERSHEY_SIMPLEX
            font_scale = 0.5
            font_thickness = 1
            
            # Label background banner
            (label_w, label_h), baseline = cv2.getTextSize(label, font, font_scale, font_thickness)
            cv2.rectangle(img, (x1, y1 - label_h - 6), (x1 + label_w, y1), color, -1)
            cv2.putText(img, label, (x1, y1 - 4), font, font_scale, (255, 255, 255), font_thickness, cv2.LINE_AA)
            
            # Overlay associated OCR items in a list below the class label
            ocr_text = ", ".join(ocr_list) if ocr_list else "No OCR label"
            cv2.putText(img, ocr_text, (x1, y2 + 15), font, 0.45, (0, 0, 255), font_thickness, cv2.LINE_AA)

        annotated_filename = "annotated_" + os.path.basename(image_path)
        dest_path = os.path.join(output_dir, annotated_filename)
        cv2.imwrite(dest_path, img)
        logger.info(f"Saved annotated image to: {dest_path}")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run Sectional Furniture Module YOLO detection + OCR pipeline.")
    parser.add_argument("--image", type=str, required=True, help="Path to input drawing image file or directory of images.")
    args = parser.parse_args()
    
    try:
        detector = SectionalDetector()
        target_path = args.image
        
        if os.path.isdir(target_path):
            logger.info(f"Processing all images in directory: {target_path}")
            supported_exts = ('.png', '.jpg', '.jpeg', '.bmp', '.tiff')
            image_files = []
            for root, _, files in os.walk(target_path):
                for f in files:
                    if f.lower().endswith(supported_exts):
                        image_files.append(os.path.join(root, f))
                        
            if not image_files:
                print(f"No supported images found in directory: {target_path}")
            else:
                print(f"Found {len(image_files)} images. Starting processing...")
                for idx, img_path in enumerate(image_files, 1):
                    print(f"[{idx}/{len(image_files)}] Processing: {os.path.basename(img_path)}")
                    try:
                        detector.detect_and_ocr(img_path, save_output=True)
                    except Exception as e:
                        logger.error(f"Failed to process {img_path}: {e}")
                print(f"\nAll images processed. Outputs saved in output/ directory.")
        else:
            results = detector.detect_and_ocr(target_path, save_output=True)
            print("\nPipeline execution results:")
            import json
            print(json.dumps(results, indent=2))
    except Exception as e:
        logger.exception(f"Unhandled exception in detect: {e}")
