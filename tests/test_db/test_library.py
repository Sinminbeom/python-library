import pytest

from python_library.db.db_row import DBRow

psycopg = pytest.importorskip("psycopg")


def test_psycopg_query(pg_conn_info):
    db_rows: list[DBRow] = list()

    with psycopg.connect(
        pg_conn_info.url, user=pg_conn_info.user_name, password=pg_conn_info.password
    ) as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT 1 AS id, 'member' AS name")
            assert cursor.description is not None

            column_names = [desc[0] for desc in cursor.description]
            for row in cursor.fetchall():
                db_row = DBRow()
                for column_index in range(len(row)):
                    db_row.push(column_names[column_index], row[column_index])
                db_rows.append(db_row)

    assert len(db_rows) == 1
    assert db_rows[0].get("id") == 1
    assert db_rows[0].get("name") == "member"
