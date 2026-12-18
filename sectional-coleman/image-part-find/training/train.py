import os
import torch
from ultralytics import YOLO
from utils import load_config, setup_logger, get_device, get_project_root

# Setup logger for training
logger = setup_logger("train", "train.log")

def train_yolo_model():
    """Runs the YOLOv11 training pipeline with the specified config parameters."""
    project_root = get_project_root()
    
    # Load configuration
    try:
        config = load_config()
    except Exception as e:
        logger.error(f"Failed to load configuration: {e}")
        return

    # Check for dataset configuration classes.yaml
    classes_yaml = os.path.join(project_root, config["dataset_path"], "classes.yaml")
    if not os.path.exists(classes_yaml):
        logger.error(f"Dataset descriptor classes.yaml not found at: {classes_yaml}. Please run preprocess.py first.")
        return

    device = get_device(config.get("device", "cpu"))
    logger.info(f"Using device: {device}")

    # Initialize model (YOLOv11 nano pre-trained detection model)
    logger.info("Initializing YOLOv11 model...")
    model = YOLO("yolo11n.pt")

    # Set up training arguments
    # Disable horizontal (fliplr) and vertical (flipud) flips to protect LAF/RAF orientations!
    train_args = {
        "data": classes_yaml,
        "epochs": config.get("epochs", 100),
        "batch": config.get("batch_size", 16),
        "lr0": config.get("learning_rate", 0.01),
        "imgsz": config.get("image_size", 640),
        "device": device,
        "optimizer": config.get("optimizer", "auto"),
        "resume": config.get("resume", False),
        "patience": config.get("early_stopping_patience", 50),
        "save": True, # Model checkpointing
        "project": os.path.join(project_root, config["model_path"]),
        "name": "yolo_sectional_train",
        "fliplr": 0.0, # CRITICAL: No horizontal flipping
        "flipud": 0.0, # CRITICAL: No vertical flipping
        "degrees": 15.0, # Custom data augmentations
        "translate": 0.1,
        "scale": 0.1,
        "perspective": 0.01,
        "exist_ok": True
    }

    logger.info(f"Starting YOLOv11 training with configuration: {train_args}")
    try:
        results = model.train(**train_args)
        logger.info("Training complete.")
    except Exception as e:
        logger.exception(f"Error during training pipeline: {e}")
        return

    # Run validation to output custom metrics
    logger.info("Running model validation...")
    try:
        val_results = model.val(data=classes_yaml, device=device)
        
        # Extract and report custom metrics
        # mAP50, mAP50-95, Precision, Recall
        mp = val_results.results_dict.get("metrics/precision(B)", 0.0)
        mr = val_results.results_dict.get("metrics/recall(B)", 0.0)
        map50 = val_results.results_dict.get("metrics/mAP50(B)", 0.0)
        map95 = val_results.results_dict.get("metrics/mAP50-95(B)", 0.0)
        
        f1_score = (2 * mp * mr) / (mp + mr) if (mp + mr) > 0 else 0.0
        
        logger.info("=== YOLOv11 Validation Metrics ===")
        logger.info(f"Precision: {mp:.4f}")
        logger.info(f"Recall: {mr:.4f}")
        logger.info(f"F1 Score: {f1_score:.4f}")
        logger.info(f"mAP@50: {map50:.4f}")
        logger.info(f"mAP@50-95: {map95:.4f}")
        logger.info("==================================")
        
        # Bounding box best/last models locations
        best_pt = os.path.join(project_root, config["model_path"], "yolo_sectional_train", "weights", "best.pt")
        last_pt = os.path.join(project_root, config["model_path"], "yolo_sectional_train", "weights", "last.pt")
        
        # Copy to the root model directory for easy access
        dest_best = os.path.join(project_root, config["model_path"], "best.pt")
        dest_last = os.path.join(project_root, config["model_path"], "last.pt")
        
        if os.path.exists(best_pt):
            import shutil
            shutil.copy(best_pt, dest_best)
            shutil.copy(last_pt, dest_last)
            logger.info(f"Model saved. Best checkpoint: {dest_best}")
            
    except Exception as e:
        logger.error(f"Error during validation: {e}")

if __name__ == "__main__":
    train_yolo_model()
