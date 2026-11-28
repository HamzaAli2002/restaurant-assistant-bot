import os
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()
client = MongoClient(os.getenv("MONGO_URI"), serverSelectionTimeoutMS=8000)
client.admin.command("ping")
print("MongoDB connected ✅")

db = client[os.getenv("MONGO_DB")]
db.test.insert_one({"hello": "world"})
print("Insert OK:", db.test.find_one({}, {"_id": 0}))
db.test.drop()