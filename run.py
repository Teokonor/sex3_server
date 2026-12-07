from app import start
from app.db import run_migrations

if __name__ == '__main__':
    run_migrations()
    start()
