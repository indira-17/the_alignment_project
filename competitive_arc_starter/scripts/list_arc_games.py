from dotenv import load_dotenv
load_dotenv()
import arc_agi
arcade = arc_agi.Arcade()
print("Available ARC environments:")
for item in getattr(arcade, "available_environments", []):
    print(item)
