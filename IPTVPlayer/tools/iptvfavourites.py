# -*- coding: utf-8 -*-
#

###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, AtomicWriteText
from Plugins.Extensions.IPTVPlayer.components.ihost import CFavItem
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads, dumps as json_dumps
###################################################

###################################################
# FOREIGN import
###################################################
import io
from os import listdir as os_listdir, path as os_path, remove as os_remove, stat as os_stat
###################################################


class IPTVFavourites:
    FILE_NAME_MACRO = 'iptv_%s.fav'
    RESERVED_GROUP_ID = 'groups'  # its item file would be the list of all groups
    GROUPS_FILE_NAME = FILE_NAME_MACRO % RESERVED_GROUP_ID
    # fields of a host's item dict that differ between two listings of the same item, or between the
    # folder of a movie and the movie inside it (the host copies the folder's dict, only "type" is
    # then video instead of category) - the film in a favourite folder counts as the favourite too.
    # meta_*: the moviemeta lookup keys (libs/moviemeta.py), derived from the title - a host that starts
    # setting them must not lose the favourites stored before
    VOLATILE_ITEM_FIELDS = ('isWatched', 'isStarted', 'desc', 'icon', 'time', 'type', 'good_for_fav',
                            'meta_type', 'meta_title', 'meta_year', 'meta_imdb')

    def __init__(self, favDir):
        self.lastError = ''
        self.favDir = favDir
        self.groups = []
        self.loadedGroups = {}
        self.delGroups = {}

    def getLastError(self):
        return self.lastError

    def load(self, groupsOnly=False):
        # False only when the list of groups cannot be read. A group whose own file is broken does not hide the
        # others: it stays without items, save() leaves its file alone and getLastError() names it
        self.lastError = ''
        ret = self._loadGroups()
        lastError = self.lastError
        if ret and not groupsOnly:
            for idx in range(len(self.groups)):
                if self._loadItems(idx):
                    self.loadedGroups[self.groups[idx]['group_id']] = True
                else:
                    lastError += self.lastError
        self.lastError = lastError
        return ret

    def save(self, groupsOnly=False):
        ret = groupsSaved = self._saveGroups()
        if not ret:
            lastError = self.lastError
        else:
            lastError = ''
        if not groupsOnly:
            for idx in range(len(self.groups)):
                if self.loadedGroups.get(self.groups[idx]['group_id'], False):
                    tmpRet = self._saveItems(idx)
                    if not tmpRet:
                        ret = False
                        lastError += self.lastError
            # not while the stored list of groups still names them
            for key in self.delGroups if groupsSaved else ():
                if self.delGroups[key]:
                    tmpRet = self._delItems(key)
                    if not tmpRet:
                        ret = False
                        lastError += self.lastError
        if not ret:
            self.lastError = lastError
        return ret

    def getGroup(self, group_id):
        idx = self._getGroupIdx(group_id)
        if -1 != idx:
            return self.groups[idx]
        else:
            return None

    def getGroups(self):
        return self.groups

    @classmethod
    def isReservedGroupId(cls, group_id):
        return str(group_id).lower() == cls.RESERVED_GROUP_ID

    def getReservedGroupError(self, group_id):
        return _("The name \"%s\" is reserved, please choose another one.") % group_id

    def addGroup(self, group):
        if self.isReservedGroupId(group['group_id']):
            self.lastError = self.getReservedGroupError(group['group_id'])
            return False
        idx = self._getGroupIdx(group['group_id'])
        if -1 == idx:
            if 'items' not in group:
                group['items'] = []
            self.groups.append(group)
            self.loadedGroups[group['group_id']] = True
            self.delGroups.pop(group['group_id'], None)
            return True
        else:
            self.lastError = _("Group \"%s\" already exists.") % group['group_id']
            return False

    def modifyGroup(self, group):
        idx = self._getGroupIdx(group['group_id'])
        if -1 != idx:
            group['items'] = self.groups[idx].get('items', [])
            self.groups[idx] = group
            return True
        else:
            return False

    def delGroup(self, group_id):
        idx = self._getGroupIdx(group_id)
        if -1 != idx:
            self.loadedGroups.pop(group_id, None)
            self.delGroups[group_id] = True
            del self.groups[idx]
            return True
        else:
            return False

    def moveGroup(self, curIndex, newIndex):
        if 0 <= curIndex and len(self.groups) > curIndex and 0 <= newIndex and len(self.groups) > newIndex:
            self.groups.insert(newIndex, self.groups.pop(curIndex))
            return True
        else:
            self.lastError = _("Wrong indexes.")
            return False

    def saveGroupItems(self, group_id):
        idx = self._getGroupIdx(group_id)
        if -1 != idx:
            return self._saveItems(idx)
        else:
            return False

    def getGroupItems(self, group_id):
        idx = self._getGroupIdx(group_id)
        if -1 != idx:
            if 'items' not in self.groups[idx]:
                # not loaded, or its file is broken
                self.lastError = self._getReadError(self._getItemsFilePath(group_id))
                return False, []
            return True, self.groups[idx]['items']
        return False, []

    def loadGroupItems(self, group_id, force=False):
        sts = False
        idx = self._getGroupIdx(group_id)
        if -1 != idx:
            if self.loadedGroups.get(group_id, False) and not force:
                return True
            sts = self._loadItems(idx)
            if sts:
                self.loadedGroups[group_id] = True
        return sts

    def addGroupItem(self, item, group_id):
        idx = self._getGroupIdx(group_id)
        if -1 != idx:
            sts, items = self.getGroupItems(group_id)
            if not sts:
                return False
            exists = False
            for tmp in items:
                if tmp.getAsDict() == item.getAsDict():
                    exists = True
                    break
            if not exists:
                items.append(item)
                return True
            else:
                self.lastError = _("The same item already exists in this group.")
        return False

    @classmethod
    def _getItemIdentity(cls, hostName, resolver, data):
        # what makes two favourites "the same item": host, resolver and the host's own item dict
        # without the fields above (a plain string, e.g. a direct link, is compared as it is)
        try:
            itemData = json_loads(data)
        except Exception:
            itemData = None
        if isinstance(itemData, dict):
            itemData = {key: value for key, value in itemData.items() if key not in cls.VOLATILE_ITEM_FIELDS}
        else:
            itemData = data
        return (hostName, resolver, itemData)

    @classmethod
    def getItemIdentityKey(cls, hostName, resolver, data):
        # _getItemIdentity() as a string, for set lookups
        return json_dumps(cls._getItemIdentity(hostName, resolver, data), sort_keys=True)

    def findItems(self, hostName, resolver, data):
        # -> [(group_id, group title, item index)] of the stored favourites equal to the given item
        target = self._getItemIdentity(hostName, resolver, data)
        found = []
        for group in self.groups:
            for idx, item in enumerate(group.get('items', [])):
                if self._getItemIdentity(item.hostName, item.resolver, item.data) == target:
                    found.append((group['group_id'], group.get('title', ''), idx))
        return found

    def findItemsOfKeys(self, keys):
        # -> [(group_id, item index, identity key)] of the stored favourites whose identity key
        # (getItemIdentityKey) is one of keys - in every group
        found = []
        for group in self.groups:
            for idx, item in enumerate(group.get('items', [])):
                key = self.getItemIdentityKey(item.hostName, item.resolver, item.data)
                if key in keys:
                    found.append((group['group_id'], idx, key))
        return found

    def delGroupItems(self, entries):
        # deletes several favourites at once, entries: [(group_id, item index)]. The highest index first, so the
        # indexes of the others stay valid; one named twice or one that is not there is left out. -> number deleted
        count = 0
        for group_id, itemIdx in sorted(set(entries), key=lambda entry: entry[1], reverse=True):
            groupIdx = self._getGroupIdx(group_id)
            if -1 != groupIdx and 0 <= itemIdx < len(self.groups[groupIdx].get('items', [])):
                del self.groups[groupIdx]['items'][itemIdx]
                count += 1
        return count

    def delGroupItem(self, itemIdx, group_id):
        idx = self._getGroupIdx(group_id)
        if -1 != idx:
            try:
                del self.groups[idx]['items'][itemIdx]
            except Exception:
                printExc()
                self.lastError = _("Item idx[%d] not found in group[%s].") % (itemIdx, group_id)
                return False
            return True
        else:
            return False

    def moveGroupItem(self, curIndex, newIndex, group_id):
        idx = self._getGroupIdx(group_id)
        if -1 != idx:
            if 0 <= curIndex and len(self.groups[idx]['items']) > curIndex and 0 <= newIndex and len(self.groups[idx]['items']) > newIndex:
                self.groups[idx]['items'].insert(newIndex, self.groups[idx]['items'].pop(curIndex))
                return True
            else:
                self.lastError = _("Wrong indexes.")
                return False
        else:
            return False

    def _getGroupIdx(self, group_id):
        for idx in range(len(self.groups)):
            if group_id == self.groups[idx]['group_id']:
                return idx
        self.lastError = _("Group with id[%s] not found.") % group_id
        return -1

    def _getItemsFilePath(self, group_id):
        return os_path.join(self.favDir, IPTVFavourites.FILE_NAME_MACRO % group_id)

    def _getReadError(self, filePath):
        return _("Error reading file \"%s\".\n") % filePath

    def _loadItems(self, groupIdx):
        ret = True
        filePath = self._getItemsFilePath(self.groups[groupIdx]['group_id'])
        if os_path.isfile(filePath):
            try:
                data = self._loadFromFile(filePath)
                printDBG("IPTVFavourites._loadItems [%s] length[%d]" % (filePath, len(data)))
                data = json_loads(data)
                favItems = []
                for item in data:
                    favItems.append(CFavItem().setFromDict(item))
                self.groups[groupIdx]['items'] = favItems
            except Exception:
                printExc()
                self.lastError = self._getReadError(filePath)
                ret = False
        else:
            self.groups[groupIdx]['items'] = []
        return ret

    def _loadGroups(self):
        ret = True
        filePath = os_path.join(self.favDir, IPTVFavourites.GROUPS_FILE_NAME)
        if os_path.isfile(filePath):
            try:
                data = self._loadFromFile(filePath)
                printDBG("IPTVFavourites._loadGroups [%s] length[%d]" % (filePath, len(data)))
                data = json_loads(data)
                if not isinstance(data, list):
                    raise ValueError('list of groups expected')
                self.groups = []
                for group in data:
                    # entries that are no group (the file was overwritten by the items of a group named like it)
                    if not isinstance(group, dict) or not group.get('group_id') or self.isReservedGroupId(group['group_id']):
                        printDBG("IPTVFavourites._loadGroups entry without a usable group_id left out")
                        self.lastError = self._getReadError(filePath)
                        continue
                    if not group.get('title'):
                        group['title'] = str(group['group_id'])
                    self.groups.append(group)
            except Exception:
                printExc()
                self.lastError = self._getReadError(filePath)
                ret = False
        else:
            self.groups = []
        if ret:
            self.loadedGroups = {}
            self.delGroups = {}
        return ret

    def _delItems(self, groupId):
        ret = True
        filePath = self._getItemsFilePath(groupId)
        if os_path.isfile(filePath):
            try:
                os_remove(filePath)
            except Exception:
                printExc()
                self.lastError = _("Error deleting file \"%s\".\n") % filePath
                ret = False
        return ret

    def _saveItems(self, groupIdx):
        ret = True
        group = self.groups[groupIdx]
        filePath = self._getItemsFilePath(group['group_id'])
        try:
            items = []
            for favItem in group['items']:
                items.append(favItem.getAsDict())
            data = json_dumps(items)
            printDBG("IPTVFavourites._saveItems [%s] items[%d]" % (filePath, len(items)))
            if not self._isStored(filePath, data):
                self._saveToFile(filePath, data)
        except Exception:
            printExc()
            self.lastError = _("Error writing file \"%s\".\n") % filePath
            ret = False
        return ret

    def _saveGroups(self):
        ret = True
        filePath = os_path.join(self.favDir, IPTVFavourites.GROUPS_FILE_NAME)
        try:
            groups = [{key: value for key, value in group.items() if key != 'items'} for group in self.groups]
            data = json_dumps(groups)
            if not self._isStored(filePath, data):
                self._saveToFile(filePath, data)
        except Exception:
            printExc()
            self.lastError = _("Error writing file \"%s\".\n") % filePath
            ret = False
        return ret

    def _isStored(self, filePath, data):
        # save() goes over every group, most of them unchanged: each write is synced to the flash
        try:
            return os_path.isfile(filePath) and self._loadFromFile(filePath) == data
        except Exception:
            printExc()
        return False

    def _saveToFile(self, filePath, data, encoding='utf-8'):
        AtomicWriteText(filePath, data, encoding)

    def _loadFromFile(self, filePath, encoding='utf-8'):
        with io.open(filePath, 'r', encoding=encoding, errors='replace', newline='') as fp:
            return fp.read()


_indexCache = {'signature': None, 'keys': frozenset()}


def getFavouritesIdentityKeys(favDir):
    # identity keys (IPTVFavourites.getItemIdentityKey) of everything stored in the favourites; read again
    # only when one of the favourites files changed, so it is cheap to ask for every list that is shown
    if not os_path.isdir(favDir):
        return frozenset()  # no favourites stored yet
    try:
        signature = []
        for fileName in sorted(os_listdir(favDir)):
            if fileName.startswith('iptv_') and fileName.endswith('.fav'):
                fileStat = os_stat(os_path.join(favDir, fileName))
                signature.append((fileName, fileStat.st_mtime, fileStat.st_size))
        if signature != _indexCache['signature']:
            helper = IPTVFavourites(favDir)
            keys = set()
            if helper.load():
                for group in helper.getGroups():
                    for item in group.get('items', []):
                        keys.add(IPTVFavourites.getItemIdentityKey(item.hostName, item.resolver, item.data))
            _indexCache['signature'] = signature
            _indexCache['keys'] = frozenset(keys)
    except Exception:
        printExc()
        _indexCache['signature'] = None
        return frozenset()
    return _indexCache['keys']
