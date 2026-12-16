import os
import sys

# The macro imports its modules as `modules.*` and reads ./data files at import, so run from src/.
SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
sys.path.insert(0, SRC)
os.chdir(SRC)
