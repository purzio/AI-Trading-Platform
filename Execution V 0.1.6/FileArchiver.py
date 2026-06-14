import os
import shutil
import logging

class FileArchiver:
    def __init__(self, logger, base_old_dir):
        """
        :param logger: The logging object from the main script.
        :param base_old_dir: Path to "Data/OperationsOld"
        """
        self.logger = logger
        self.base_old_dir = base_old_dir

    def archive_expired_file(self, f_path, date_str):
        """Moves an expired .txt file and its .retry sidecar to the archive."""
        filename = os.path.basename(f_path)
        target_dir = os.path.join(self.base_old_dir, date_str)
        
        # Ensure the date folder exists in OperationsOld
        os.makedirs(target_dir, exist_ok=True)
        
        dest_path = os.path.join(target_dir, filename)
        
        try:
            # Move the main signal file
            shutil.move(f_path, dest_path)
            
            # Also move the .retry file if it exists
            retry_file = f_path + ".retry"
            if os.path.exists(retry_file):
                shutil.move(retry_file, dest_path + ".retry")
                
            print(f"--- [ARCHIVE] {filename} was expired. Moved to OperationsOld/{date_str} ---")
            return True
        except Exception as e:
            self.logger.error(f"❌ Failed to archive {filename}: {e}")
            return False