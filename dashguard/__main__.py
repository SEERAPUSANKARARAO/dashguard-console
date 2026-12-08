import sys

from dashguard.cli import main
from dashguard.envfile import load_dotenv

load_dotenv()  # optional ./.env with model API keys; shell variables take precedence
sys.exit(main())
