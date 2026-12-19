def rows(con, sql, *args):
    """Run a query and return a list of dicts."""
    cursor = con.execute(sql, list(args))
    columns = [d[0] for d in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]
