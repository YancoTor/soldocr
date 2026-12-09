import sys
from sqlalchemy.orm import Session
from database import User, init_db, SessionLocal
from auth import get_password_hash

def add_user(username, password, role="user"):
    db = SessionLocal()
    try:
        # Check if exists
        existing = db.query(User).filter(User.username == username).first()
        if existing:
            print(f"User {username} already exists. Updating password.")
            existing.hashed_password = get_password_hash(password)
            existing.role = role
        else:
            new_user = User(username=username, hashed_password=get_password_hash(password), role=role)
            db.add(new_user)
            print(f"User {username} created.")
        
        db.commit()
    except Exception as e:
        print(f"Error: {e}")
    finally:
        db.close()

def list_users():
    db = SessionLocal()
    users = db.query(User).all()
    print(f"{'ID':<5} {'Username':<20} {'Role':<10}")
    print("-" * 40)
    for u in users:
        print(f"{u.id:<5} {u.username:<20} {u.role:<10}")
    db.close()

def delete_user(username):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user:
            db.delete(user)
            db.commit()
            print(f"User {username} deleted.")
        else:
            print(f"User {username} not found.")
    except Exception as e:
        print(f"Error: {e}")
    finally:
        db.close()

def main():
    init_db()
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python manage_users.py add <username> <password> [role]")
        print("  python manage_users.py add <username> <password> [role]")
        print("  python manage_users.py delete <username>")
        print("  python manage_users.py list")
        return

    command = sys.argv[1]
    
    if command == "add":
        if len(sys.argv) < 4:
            print("Usage: python manage_users.py add <username> <password> [role]")
            return
        username = sys.argv[2]
        password = sys.argv[3]
        role = sys.argv[4] if len(sys.argv) > 4 else "user"
        add_user(username, password, role)
    elif command == "list":
        list_users()
    elif command == "delete":
        if len(sys.argv) < 3:
            print("Usage: python manage_users.py delete <username>")
            return
        username = sys.argv[2]
        delete_user(username)
    else:
        print("Unknown command")

if __name__ == "__main__":
    main()
