import os
import sys
import yaml
import logging
from typing import Dict, Any

def get_project_root() -> str:
    """Returns the absolute path of the project root directory."""
    return os.path.dirname(os.path.abspath(__file__))

def load_config(config_path: str = None) -> Dict[str, Any]:
    """Loads the YAML configuration file.
    
    Args:
        config_path: Optional path to the config file. Defaults to project root config.yaml.
    """
    if config_path is None:
        config_path = os.path.join(get_project_root(), "config.yaml")
        
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"Configuration file not found at: {config_path}")
        
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
        
    return config

def setup_logger(name: str, log_file: str, level=logging.INFO) -> logging.Logger:
    """Sets up a logger that outputs to both a file and console.
    
    Args:
        name: Name of the logger.
        log_file: Relative path to the log file within project logs directory.
        level: Logging level.
    """
    project_root = get_project_root()
    logs_dir = os.path.join(project_root, "logs")
    os.makedirs(logs_dir, exist_ok=True)
    
    log_path = os.path.join(logs_dir, log_file)
    
    logger = logging.getLogger(name)
    logger.setLevel(level)
    
    # Avoid duplicate handlers if logger is re-initialized
    if not logger.handlers:
        formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        
        # File handler
        file_handler = logging.FileHandler(log_path, encoding='utf-8')
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        
        # Console handler
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)
        
    return logger

def get_device(device_setting: str) -> str:
    """Determines PyTorch device from config string.
    
    Args:
        device_setting: Device configuration string ('cpu', '0', 'cuda', etc.)
    """
    import torch
    if device_setting == "cpu":
        return "cpu"
    if device_setting.isdigit() or device_setting.startswith("cuda"):
        if torch.cuda.is_available():
            return f"cuda:{device_setting}" if device_setting.isdigit() else device_setting
        else:
            print("CUDA device requested but CUDA is not available. Falling back to CPU.")
            return "cpu"
    return "cpu"

def calculate_distance(box1_center, box2_center) -> float:
    """Calculates Euclidean distance between two 2D points (x, y)."""
    import math
    return math.sqrt((box1_center[0] - box2_center[0])**2 + (box1_center[1] - box2_center[1])**2)

def read_image(image_path: str):
    """Reads an image from path, falling back to PIL if cv2 fails on corrupt JPEGs."""
    import cv2
    import numpy as np
    from PIL import Image
    
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"Image not found at: {image_path}")
        
    try:
        img = cv2.imread(image_path)
        if img is not None:
            return img
    except Exception:
        pass
        
    # PIL Fallback for slightly corrupt JPEG headers
    try:
        pil_img = Image.open(image_path)
        if pil_img.mode != "RGB":
            pil_img = pil_img.convert("RGB")
        return cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    except Exception as e:
        raise ValueError(f"Failed to read image at: {image_path} (cv2 & PIL fallback both failed: {e})")
