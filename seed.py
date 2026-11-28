import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# Intha import thaan unga Firebase-ah auto-ah initialize pannum
from app.database import db
from app.core.security import hash_password
import uuid

def create_admin():
    admin_email = "rohiltechtrainee@gmail.com"
    admin_password = "admin123"

    existing = db.collection("users").where("email", "==", admin_email).limit(1).get()
    if existing:
        print(f"Admin user already exists: {admin_email}")
        return

    user_id = str(uuid.uuid4())
    db.collection("users").document(user_id).set({
        "name": "Super Admin",
        "email": admin_email,
        "password_hash": hash_password(admin_password),
        "profile_image": "",
        "role": "admin",
        "created_at": db.SERVER_TIMESTAMP, 
    })
    print("Admin user created successfully!")
    print(f"Email: {admin_email}")
    print(f"Password: {admin_password}")

if __name__ == "__main__":
    create_admin()