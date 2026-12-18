import os
import shutil
import random
import cv2
import numpy as np
import yaml
from typing import List, Tuple, Dict, Any
from utils import load_config, setup_logger, get_project_root, read_image

# Setup logger for preprocessing
logger = setup_logger("preprocess", "preprocess.log")

class ImagePreprocessor:
    """Class to handle all image preprocessing using OpenCV."""
    
    @staticmethod
    def read_image(image_path: str) -> np.ndarray:
        """Reads an image from path using the utility function with PIL fallback."""
        return read_image(image_path)

    @staticmethod
    def resize_image(image: np.ndarray, target_size: Tuple[int, int] = (640, 640)) -> np.ndarray:
        """Resizes the image to target dimensions."""
        return cv2.resize(image, target_size, interpolation=cv2.INTER_AREA)

    @staticmethod
    def to_grayscale(image: np.ndarray) -> np.ndarray:
        """Converts BGR image to grayscale."""
        if len(image.shape) == 3:
            return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        return image

    @staticmethod
    def apply_adaptive_threshold(gray_image: np.ndarray) -> np.ndarray:
        """Applies adaptive thresholding for clear technical drawings lines."""
        return cv2.adaptiveThreshold(
            gray_image, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
            cv2.THRESH_BINARY, 11, 2
        )

    @staticmethod
    def apply_binary_threshold(gray_image: np.ndarray, thresh_val: int = 127) -> np.ndarray:
        """Applies simple binary thresholding."""
        _, thresh = cv2.threshold(gray_image, thresh_val, 255, cv2.THRESH_BINARY)
        return thresh

    @staticmethod
    def remove_noise(image: np.ndarray) -> np.ndarray:
        """Applies bilateral filtering to preserve edges while removing noise."""
        if len(image.shape) == 3:
            return cv2.bilateralFilter(image, 9, 75, 75)
        else:
            # For grayscale, convert temporarily to BGR to apply bilateral filter or use GaussianBlur
            return cv2.GaussianBlur(image, (3, 3), 0)

    @staticmethod
    def enhance_contrast(gray_image: np.ndarray) -> np.ndarray:
        """Enhances contrast using CLAHE (Contrast Limited Adaptive Histogram Equalization)."""
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        return clahe.apply(gray_image)

    @staticmethod
    def apply_morphological_ops(binary_image: np.ndarray, op_type: str = "close") -> np.ndarray:
        """Applies morphological operations (opening or closing)."""
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        if op_type == "close":
            return cv2.morphologyEx(binary_image, cv2.MORPH_CLOSE, kernel)
        elif op_type == "open":
            return cv2.morphologyEx(binary_image, cv2.MORPH_OPEN, kernel)
        return binary_image

    @staticmethod
    def deskew_image(image: np.ndarray) -> np.ndarray:
        """Estimates rotation skew angle of the drawing and rotates it back."""
        gray = ImagePreprocessor.to_grayscale(image)
        # Threshold to invert image (text becomes white, background black)
        _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        
        # Find coordinates of all text/line pixels
        coords = np.column_stack(np.where(thresh > 0))
        if len(coords) == 0:
            return image
            
        angle = cv2.minAreaRect(coords)[-1]
        
        # Adjust angle format
        if angle < -45:
            angle = -(90 + angle)
        elif angle > 45:
            angle = 90 - angle
        else:
            angle = -angle
            
        if abs(angle) < 0.5:
            return image  # Don't rotate if skew is negligible
            
        (h, w) = image.shape[:2]
        center = (w // 2, h // 2)
        M = cv2.getRotationMatrix2D(center, angle, 1.0)
        rotated = cv2.warpAffine(image, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        logger.info(f"Deskewed image. Estimated rotation angle: {angle:.2f} degrees")
        return rotated

    @staticmethod
    def normalize_image(image: np.ndarray) -> np.ndarray:
        """Normalizes image pixel values to range [0, 1]."""
        return image.astype(np.float32) / 255.0

    @staticmethod
    def preprocess_full_pipeline(image_path: str, target_size: Tuple[int, int] = (640, 640)) -> np.ndarray:
        """Performs full OpenCV preprocessing pipeline."""
        img = ImagePreprocessor.read_image(image_path)
        img = ImagePreprocessor.deskew_image(img)
        img = ImagePreprocessor.remove_noise(img)
        
        # Convert to grayscale and apply contrast enhancement
        gray = ImagePreprocessor.to_grayscale(img)
        enhanced = ImagePreprocessor.enhance_contrast(gray)
        
        # Thresholding
        thresh = ImagePreprocessor.apply_adaptive_threshold(enhanced)
        
        # Resize to target
        resized = cv2.resize(thresh, target_size, interpolation=cv2.INTER_AREA)
        
        # Convert back to 3 channel to suit YOLOv11 expected channel count
        color_output = cv2.cvtColor(resized, cv2.COLOR_GRAY2BGR)
        return color_output


class DatasetSplitter:
    """Splits raw dataset (images + YOLO labels) into train/valid/test directories."""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.project_root = get_project_root()
        
        # Define paths
        self.raw_dir = os.path.join(self.project_root, config["dataset_path"], "raw")
        self.processed_dir = os.path.join(self.project_root, config["dataset_path"], "processed")
        self.labels_dir = os.path.join(self.project_root, config["dataset_path"], "labels")
        
        self.train_images = os.path.join(self.project_root, config["train_path"], "images")
        self.train_labels = os.path.join(self.project_root, config["train_path"], "labels")
        self.val_images = os.path.join(self.project_root, config["validation_path"], "images")
        self.val_labels = os.path.join(self.project_root, config["validation_path"], "labels")
        self.test_images = os.path.join(self.project_root, config["test_path"], "images")
        self.test_labels = os.path.join(self.project_root, config["test_path"], "labels")

    def create_dirs(self):
        """Creates target directory structures."""
        dirs = [
            self.raw_dir, self.processed_dir, self.labels_dir,
            self.train_images, self.train_labels,
            self.val_images, self.val_labels,
            self.test_images, self.test_labels,
            os.path.join(self.project_root, self.config["output_path"]),
            os.path.join(self.project_root, self.config["model_path"])
        ]
        for d in dirs:
            os.makedirs(d, exist_ok=True)
        logger.info("Successfully initialized directory structure.")

    def write_yolo_classes_yaml(self):
        """Writes the classes.yaml file required by YOLO model."""
        yaml_path = os.path.join(self.project_root, self.config["dataset_path"], "classes.yaml")
        classes_list = self.config["classes"]
        classes_dict = {i: c for i, c in enumerate(classes_list)}
        
        yolo_data = {
            "path": os.path.join(self.project_root, self.config["dataset_path"]),
            "train": "train/images",
            "val": "valid/images",
            "test": "test/images",
            "names": classes_dict
        }
        
        with open(yaml_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(yolo_data, f, default_flow_style=False)
        logger.info(f"YOLO dataset config written to: {yaml_path}")

    def split(self, train_ratio: float = 0.7, val_ratio: float = 0.2, test_ratio: float = 0.1):
        """Splits raw files into train, valid, and test sets.
        
        It looks in dataset/raw/ for raw images, runs preprocessing, saves
        processed images to split images folders, and copies corresponding labels from dataset/labels/.
        """
        # Find raw images
        supported_exts = ('.png', '.jpg', '.jpeg', '.bmp', '.tiff')
        raw_files = [f for f in os.listdir(self.raw_dir) if f.lower().endswith(supported_exts)]
        
        if not raw_files:
            logger.warning(f"No raw images found in {self.raw_dir}. Please place images there.")
            return

        # Shuffle files
        random.seed(42)
        random.shuffle(raw_files)
        
        n_total = len(raw_files)
        n_train = int(n_total * train_ratio)
        n_val = int(n_total * val_ratio)
        
        train_set = raw_files[:n_train]
        val_set = raw_files[n_train:n_train + n_val]
        test_set = raw_files[n_train + n_val:]
        
        splits = [
            ("train", train_set, self.train_images, self.train_labels),
            ("valid", val_set, self.val_images, self.val_labels),
            ("test", test_set, self.test_images, self.test_labels)
        ]
        
        img_size = self.config.get("image_size", 640)
        
        for name, files, img_dest, lbl_dest in splits:
            logger.info(f"Processing split '{name}' with {len(files)} files...")
            for fn in files:
                src_img_path = os.path.join(self.raw_dir, fn)
                
                # Run OpenCV Preprocessing Pipeline
                try:
                    processed_img = ImagePreprocessor.preprocess_full_pipeline(src_img_path, (img_size, img_size))
                    dest_img_path = os.path.join(img_dest, fn)
                    cv2.imwrite(dest_img_path, processed_img)
                except Exception as e:
                    logger.error(f"Error preprocessing {fn}: {e}")
                    continue
                
                # Check for corresponding label (.txt)
                base_name, _ = os.path.splitext(fn)
                label_fn = base_name + ".txt"
                src_label_path = os.path.join(self.labels_dir, label_fn)
                
                if os.path.exists(src_label_path):
                    dest_label_path = os.path.join(lbl_dest, label_fn)
                    shutil.copy(src_label_path, dest_label_path)
                else:
                    # Create empty label file for background images if label doesn't exist
                    open(os.path.join(lbl_dest, label_fn), 'w').close()
                    logger.debug(f"Created empty label file for background image: {label_fn}")

        logger.info("Dataset split and preprocessed successfully.")

def apply_augmentations(image: np.ndarray) -> List[np.ndarray]:
    """Generates augmented versions of an image (no horizontal/vertical flips)."""
    augmented = []
    
    # 1. Rotation (15 degrees)
    (h, w) = image.shape[:2]
    center = (w // 2, h // 2)
    M = cv2.getRotationMatrix2D(center, 15, 1.0)
    rotated = cv2.warpAffine(image, M, (w, h), borderMode=cv2.BORDER_REPLICATE)
    augmented.append(rotated)
    
    # 2. Scaling (0.8x)
    scaled = cv2.resize(image, None, fx=0.8, fy=0.8, interpolation=cv2.INTER_LINEAR)
    # Pad back to original dimensions
    sh_h, sh_w = scaled.shape[:2]
    pad_h = (h - sh_h) // 2
    pad_w = (w - sh_w) // 2
    padded = cv2.copyMakeBorder(scaled, pad_h, h - sh_h - pad_h, pad_w, w - sh_w - pad_w, cv2.BORDER_REPLICATE)
    augmented.append(padded)
    
    # 3. Translation
    M_t = np.float32([[1, 0, 30], [0, 1, -20]])
    translated = cv2.warpAffine(image, M_t, (w, h), borderMode=cv2.BORDER_REPLICATE)
    augmented.append(translated)
    
    # 4. Brightness Adjustment
    bright = cv2.convertScaleAbs(image, alpha=1.0, beta=40)
    augmented.append(bright)
    
    # 5. Contrast Adjustment
    contrast = cv2.convertScaleAbs(image, alpha=1.4, beta=0)
    augmented.append(contrast)
    
    # 6. Blur
    blurred = cv2.GaussianBlur(image, (5, 5), 0)
    augmented.append(blurred)
    
    # 7. Gaussian Noise
    noise = np.random.normal(0, 15, image.shape).astype(np.uint8)
    noisy = cv2.add(image, noise)
    augmented.append(noisy)
    
    return augmented

if __name__ == "__main__":
    try:
        config = load_config()
        splitter = DatasetSplitter(config)
        splitter.create_dirs()
        splitter.write_yolo_classes_yaml()
        splitter.split()
    except Exception as e:
        logger.exception(f"Unhandled exception in preprocess: {e}")
