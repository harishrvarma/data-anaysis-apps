import json
from typing import Dict, Any
from utils import setup_logger

# Setup logger for JSON exporting
logger = setup_logger("export_json", "export_json.log")

def save_to_json(data: Dict[str, Any], filepath: str):
    """Exports structured data dictionary to a JSON file.
    
    Args:
        data: Dictionary matching expected JSON schema.
        filepath: Destination file path.
    """
    logger.info(f"Exporting results to JSON at: {filepath}")
    try:
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        logger.info(f"JSON export completed successfully.")
    except Exception as e:
        logger.error(f"Failed to export JSON file: {e}")
        raise e
