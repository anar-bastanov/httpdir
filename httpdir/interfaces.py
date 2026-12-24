import ctypes
import os
import socket


def _windows_down(adapters):
    from ctypes.wintypes import BYTE, DWORD, WCHAR

    class InterfaceRow(ctypes.Structure):
        """MIB_IFROW includes all counters written by GetIfEntry."""

        _fields_ = [
            ("name", WCHAR * 256),
            ("index", DWORD),
            ("type", DWORD),
            ("mtu", DWORD),
            ("speed", DWORD),
            ("address_length", DWORD),
            ("address", BYTE * 8),
            ("admin_status", DWORD),
            ("oper_status", DWORD),
            ("counters_and_length", DWORD * 14),
            ("description", BYTE * 256),
        ]

    get_entry = ctypes.WinDLL("iphlpapi").GetIfEntry
    get_entry.argtypes = [ctypes.POINTER(InterfaceRow)]
    get_entry.restype = DWORD
    connected, operational = 4, 5

    down = set()
    for adapter in adapters:
        if not adapter.index:
            continue
        row = InterfaceRow(index=adapter.index)
        if get_entry(ctypes.byref(row)) == 0 and (
            row.admin_status != 1
            or row.oper_status not in (connected, operational)
        ):
            down.add(adapter.name)
    return down


def _posix_down():
    class Interface(ctypes.Structure):
        """The common prefix of struct ifaddrs on Linux and macOS."""

    pointer = ctypes.POINTER(Interface)
    Interface._fields_ = [
        ("next", pointer),
        ("name", ctypes.c_char_p),
        ("flags", ctypes.c_uint),
    ]
    libc = ctypes.CDLL(None, use_errno=True)
    libc.getifaddrs.argtypes = [ctypes.POINTER(pointer)]
    libc.freeifaddrs.argtypes = [pointer]
    libc.freeifaddrs.restype = None
    head = pointer()
    if libc.getifaddrs(ctypes.byref(head)):
        raise OSError(ctypes.get_errno(), "Cannot read interface flags")

    required = getattr(socket, "IFF_UP", 1) | getattr(
        socket, "IFF_RUNNING", 64
    )
    down = set()
    try:
        entry = head
        while entry:
            interface = entry.contents
            if interface.name and interface.flags & required != required:
                down.add(os.fsdecode(interface.name))
            entry = interface.next
    finally:
        libc.freeifaddrs(head)
    return down


def disconnected(adapters):
    """Omit only interfaces the OS reports as unavailable."""
    try:
        if os.name == "nt":
            return _windows_down(adapters)
        return _posix_down()
    except (AttributeError, OSError):
        return set()
