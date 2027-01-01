"""CLI: generate all PDFs once (used by scheduler/cron/manual runs).

  python -m app.generate_reports
"""
from app.reports import generate_all


def main():
    made = generate_all()
    for p in made:
        print(p)
    print(f"Generated {len(made)} reports.")


if __name__ == "__main__":
    main()
