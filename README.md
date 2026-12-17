# bullet-journal
bullet-journal-capstone
this project is a project to help users who dont want to store all the natural journals have a place to store there journals safetly
and anonomymous even to the admins.This project will help users on time management, complete task, but most of all Help you figure out what is benefitin
g your future or habits that hinder you from completing your task for the day. This will help users by Reflections am,
pm, daily, weekly, monthly, and yearly to see there own personal growth. You can express mental stresses that you feel hold you back, 
and figure out ways to work on them from looking at your habits. Knowing what to implement to benefit your future and even relationship, mental health, 
but mainly focus on you and your loved ones not things that are out of your control.This is why Reflecting helps you find your own troubles.

Yhis is a idea based off of The Author of the Book The bullet Journal Method

## Run it on your computer

You need Python 3.8 or newer.

```
git clone https://github.com/mattymomo1993/bullet-journal.git
cd bullet-journal
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
DJANGO_DEBUG=1 python manage.py runserver      # Windows: set DJANGO_DEBUG=1 && python manage.py runserver
```

Open http://127.0.0.1:8000/register/, make an account, and you land on today's page.

Run the tests with `python manage.py test profilejournal`.

## How the journal works (Bullet Journal Method)

- **Daily Log**: rapid-log short lines. `•` task, `○` event (type `o ` first), `–` note (type `- ` first).
  Start a line with `* ` for priority or `! ` for an idea. Click a `•` to mark it done (`×`).
- **Migration**: each morning, unfinished tasks from earlier days wait at the top of today's page.
  Move each one to today (`>`), schedule it for a later month (`<`), or strike it out.
- **Monthly Log**: a calendar of the month's events next to the month's task list.
- **Future Log**: the next six months, for things that aren't due yet.
- **Collections**: Assignments, Reflections (morning and evening), and a monthly **habit tracker** with charts.
- **Scrapbook**: tape photos onto any day, or draw sketches and charts on the sketch pad.

Photos and drawings are private: they are stored outside the public media folder (`private_media/`)
and only shown to the person who added them.

## Settings for a live server

| Variable | What it does |
| --- | --- |
| `DJANGO_SECRET_KEY` | Set a new random value. The fallback in `settings.py` is public. |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated web addresses the site answers on. |
| `DJANGO_DEBUG` | Leave unset live. Set to `1` only on your own computer. |

The app stores its data in SQLite and photos on disk, so it needs a host with a persistent disk.
