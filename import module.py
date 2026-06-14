import importlib
import subprocess
import sys
import os

def install_and_import(package_name):
    # Mapping the install name to the actual import name
    import_map = {
        "python-dotenv": "dotenv",
        "MetaTrader5": "MetaTrader5"
    }
    
    import_name = import_map.get(package_name, package_name)
    
    try:
        return importlib.import_module(import_name)
    except ImportError:
        print(f"--- {import_name} not found. Installing {package_name} into this environment... ---")
        # sys.executable points to the python.exe in your current environment
        subprocess.check_call([sys.executable, "-m", "pip", "install", package_name])
        return importlib.import_module(import_name)

imported_modules = {}

# Standard library
imported_modules['math'] = importlib.import_module('math')

try:
    with open('requirements.txt', 'r') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            
            # Cleans 'MetaTrader5' to just 'MetaTrader5' 
            name = line.split(']')[-1].split('==')[0].split('>')[0].split('<')[0].strip()
            
            if name:
                try:
                    imported_modules[name] = install_and_import(name)
                except Exception as e:
                    print(f"Error handling {name}: {e}")

except FileNotFoundError:
    print("requirements.txt not found in the current directory.")

# Now that dotenv is definitely installed and imported, load your .env file
if 'dotenv' in imported_modules:
    from dotenv import load_dotenv
    load_dotenv() # This looks for the .env file in the same folder
    print("Environment variables from .env loaded.")

# Final check
if 'math' in imported_modules:
    print(f"Math check: sqrt(64) is {imported_modules['math'].sqrt(64)}")