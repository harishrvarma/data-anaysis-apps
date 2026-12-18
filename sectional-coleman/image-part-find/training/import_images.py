import os
import shutil
from utils import setup_logger, get_project_root

logger = setup_logger("import_images", "import_images.log")

def import_all_images():
    """Recursively walks through ../images and copies all image files to dataset/raw/
    renaming them using the folder hierarchy to prevent collisions.
    """
    project_root = get_project_root()
    source_dir = os.path.abspath(os.path.join(project_root, "..", "images"))
    dest_dir = os.path.join(project_root, "dataset", "raw")
    
    os.makedirs(dest_dir, exist_ok=True)
    
    if not os.path.exists(source_dir):
        logger.error(f"Source images folder not found at: {source_dir}")
        print(f"Error: Source images folder not found at: {source_dir}")
        return
        
    logger.info(f"Importing images from {source_dir} to {dest_dir}...")
    print(f"Scanning: {source_dir}...")
    
    supported_exts = ('.png', '.jpg', '.jpeg', '.bmp', '.tiff')
    count = 0
    
    for root, _, files in os.walk(source_dir):
        for f in files:
            if f.lower().endswith(supported_exts):
                src_path = os.path.join(root, f)
                
                # Get relative path from source_dir to determine brand/collection
                rel_path = os.path.relpath(src_path, source_dir)
                path_parts = rel_path.split(os.sep)
                
                # Construct unique prefix based on parent directory names (e.g. Catnapper_Rockport_filename.jpg)
                prefix_parts = [p.replace(" ", "_") for p in path_parts[:-1]]
                if prefix_parts:
                    new_filename = f"{'_'.join(prefix_parts)}_{f}"
                else:
                    new_filename = f
                    
                dest_path = os.path.join(dest_dir, new_filename)
                
                try:
                    shutil.copy2(src_path, dest_path)
                    logger.info(f"Copied: {rel_path} -> {new_filename}")
                    count += 1
                except Exception as e:
                    logger.error(f"Failed to copy {rel_path}: {e}")
                    
    print(f"\nSuccessfully imported {count} images to {dest_dir}.")
    logger.info(f"Successfully imported {count} images.")

if __name__ == "__main__":
    import_all_images()
