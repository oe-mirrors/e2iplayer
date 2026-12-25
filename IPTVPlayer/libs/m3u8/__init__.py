
import urllib.parse

from .model import M3U8, Playlist
from .parser import parse

__all__ = 'M3U8', 'Playlist', 'inits', 'parse'


def _base_uri(uri):
    '''
    The playlist address without query and fragment: relative child URIs resolve
    against it with a plain urljoin(), also one that is only a query ("?quality=720").
    '''
    return urllib.parse.urlunsplit(urllib.parse.urlsplit(uri)._replace(query='', fragment=''))


def inits(content, uri):
    '''
    Given a string with a m3u8 content and uri from which
    this content was downloaded returns a M3U8 object.
    (The playlist itself is always fetched by the caller through pCommon.)
    '''
    base_uri = _base_uri(uri) if uri else None
    return M3U8(content, base_uri=base_uri, uri=uri)
