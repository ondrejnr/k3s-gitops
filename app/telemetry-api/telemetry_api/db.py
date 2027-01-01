import psycopg

from . import config


def connect():
    return psycopg.connect(**config.db_conninfo())
