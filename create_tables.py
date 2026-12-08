import psycopg
from db_config import DB_SETTINGS

with psycopg.connect(**DB_SETTINGS) as conn:
    with conn.cursor() as cur:
        # start fresh each time this runs
        cur.execute("DROP TABLE IF EXISTS changes, family_children, families, people")

        cur.execute("""
            CREATE TABLE people (
                id        TEXT PRIMARY KEY,
                forenames TEXT,
                surname   TEXT,
                birth     INTEGER,
                death     INTEGER,
                gender    TEXT
            )
        """)

        cur.execute("""
            CREATE TABLE families (
                id        TEXT PRIMARY KEY,
                father_id TEXT REFERENCES people(id),
                mother_id TEXT REFERENCES people(id)
            )
        """)

        cur.execute("""
            CREATE TABLE family_children (
                family_id TEXT REFERENCES families(id),
                child_id  TEXT REFERENCES people(id),
                PRIMARY KEY (family_id, child_id)
            )
        """)

        cur.execute("""
                    CREATE TABLE changes (
                        id SERIAL PRIMARY KEY, 
                        changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, 
                        person_id TEXT,
                        description TEXT
                    )
                    """)

    print("Tables created!")