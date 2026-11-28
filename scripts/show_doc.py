import os, sys
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()
col = MongoClient(os.environ["MONGO_URI"])[os.environ["MONGO_DB"]]["documents"]
d = col.find_one({"title": {"$regex": sys.argv[1], "$options": "i"}})
print(d["text"] if d else "not found")