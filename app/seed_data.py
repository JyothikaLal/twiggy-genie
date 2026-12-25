from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from app.dataset import load_catalogue
from app.db import SessionLocal
from app.models import Restaurant, Dish

def upsert(db, model, rows):
    # Chunk to keep bound parameter count modest; missing records aren't silently deleted.
    for start in range(0, len(rows), 250):
        stmt = insert(model).values(rows[start:start+250])
        stmt = stmt.on_conflict_do_update(
            index_elements=[model.id],
            set_={column.name: getattr(stmt.excluded, column.name)
                  for column in model.__table__.columns if column.name != "id"},
        )
        db.execute(stmt)

def main():
    restaurants, dishes, _ = load_catalogue()
    with SessionLocal.begin() as db:
        upsert(db, Restaurant, restaurants)
        upsert(db, Dish, dishes)
        nr = db.scalar(select(func.count()).select_from(Restaurant))
        nd = db.scalar(select(func.count()).select_from(Dish))
        if (nr,nd) != (120,3000):
            raise RuntimeError(f"Unexpected counts after seed: {nr} restaurants, {nd} dishes")
    print(f"Seeded and verified {nr} restaurants and {nd} dishes.")
    print("Original IDs preserved; seeding is repeatable.")

if __name__ == "__main__":
    main()
