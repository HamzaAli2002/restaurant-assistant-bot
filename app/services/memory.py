"""Conversation memory: per user + session messages and state (MongoDB)."""
from datetime import datetime, timezone

from app import config


def conv_id(uid, sid):
    return f"{uid}:{sid}"


def load_conv(uid, sid):
    d = config.conv.find_one({"_id": conv_id(uid, sid)}) or {}
    return d.get("messages", []), d.get("state", {})


def save_conv(uid, sid, new_msgs, state):
    config.conv.update_one({"_id": conv_id(uid, sid)},
                           {"$push": {"messages": {"$each": new_msgs, "$slice": -config.MAX_HISTORY}},
                            "$set": {"state": state, "user_id": uid, "session_id": sid,
                                     "updated_at": datetime.now(timezone.utc)}}, upsert=True)


def delete_conv(uid, sid):
    config.conv.delete_one({"_id": conv_id(uid, sid)})
