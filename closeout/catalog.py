from sqlite3 import Connection

from closeout.entries import serialize_book_entry
from closeout.storage import ClosedBook, find_book
from loading.database import read_transaction


class UnknownBook(LookupError):
    pass


def get_book(connection: Connection, book_id: int) -> ClosedBook:
    with read_transaction(connection):
        book = find_book(connection, book_id)
    if book is None:
        raise UnknownBook(book_id)
    return book


def serialize_book(book: ClosedBook) -> dict:
    return {
        'book_id': book.book_id,
        'session_id': book.session_id,
        'load_id': book.load_id,
        'edition_id': book.edition_id,
        'close_request_id': book.close_request_id,
        'entries': [serialize_book_entry(entry) for entry in book.entries],
    }
