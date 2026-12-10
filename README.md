how to run:
create a fresh env:
py -m venv .venv
.venv\Scripts\activate

install deps
pip install -r requirements.txt

load demo data:
flask --app run seed

start app:
python run.py
