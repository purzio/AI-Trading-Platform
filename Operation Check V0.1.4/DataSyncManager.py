import os
import shutil
from datetime import datetime

class DataSyncManager:
    """
    Manages synchronization of daily operation folders between different modules.
    Scope: Copies daily folders and their contents from 'Operation Check' to 'Execution'.
    """
    def __init__(self):
        # Identify the current folder (Operation Check V0.1.4)
        self.current_dir = os.path.dirname(os.path.abspath(__file__))
        
        # Identify the Root Folder (AI AGENT V0.1.6) by going up one level
        self.root_dir = os.path.dirname(self.current_dir)
        
        # Format the daily folder name (e.g., 03_05_2026)
        self.today_str = datetime.now().strftime("%d_%m_%Y")
        
        # Source Path: Inside shared root\Data\OperationTarget
        self.source_path = os.path.join(self.root_dir, "Data", "OperationTarget", self.today_str)

        # Destination Path: Inside shared root\Data\OperationTarget
        self.dest_path = os.path.join(self.root_dir, "Data", "OperationTarget", self.today_str)

    def sync_today_folder(self):
        """
        Performs a full sync. Creates the destination folder if it doesn't exist 
        and copies all new/updated files.
        """
        # STEP 1: Verify source exists before proceeding
        if not os.path.exists(self.source_path):
            print(f"SYNC: Source folder not found yet ({self.today_str}). Skipping sync.")
            return

        # STEP 2: Create destination folder hierarchy if missing
        if not os.path.exists(self.dest_path):
            os.makedirs(self.dest_path)
            print(f"SYNC: Created destination folder: {self.dest_path}")

        # STEP 3: Iterate through files and copy only what is new
        files_copied = 0
        for file_name in os.listdir(self.source_path):
            src_file = os.path.join(self.source_path, file_name)
            dst_file = os.path.join(self.dest_path, file_name)

            # Copy file if it doesn't exist in destination or has been updated
            if os.path.isfile(src_file):
                if not os.path.exists(dst_file):
                    shutil.copy2(src_file, dst_file) # copy2 preserves timestamps
                    files_copied += 1

        if files_copied > 0:
            print(f"SYNC COMPLETE: {files_copied} files copied to Execution module.")