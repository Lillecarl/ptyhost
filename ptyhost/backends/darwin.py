"""
Tools for Darwin. (Mac OS X.)
"""

from __future__ import annotations

import os
from ctypes import byref, c_char, c_int, c_size_t, c_ubyte, c_uint, c_uint64, c_ulong, c_void_p, cdll, pointer

__all__ = ["get_proc_argv0", "get_proc_cwd", "get_proc_info", "get_proc_name"]

# Current Values as of El Capitan

# /usr/include/sys/sysctl.h
CTL_KERN = 1
KERN_PROC = 14
KERN_PROC_PID = 1
KERN_PROC_PGRP = 2
KERN_PROCARGS2 = 49

# /usr/include/sys/param.h
MAXCOMLEN = 16

# kinfo_proc (/usr/include/sys/sysctl.h)
#  \-> extern_proc (/usr/include/sys/proc.h)
P_COMM_OFFSET = 243

# Finding the type for PIDs was *interesting*
# pid_t in /usr/include/sys/types.h -> \
#   pid_t in /usr/include/sys/_types/_pid_t.h -> \
#   __darwin_pid_t -> /usr/include/sys/_types.h -> \
#   __int32_t

LIBC = None


def _init():
    """
    Initialize ctypes DLL link.
    """
    global LIBC

    if LIBC is None:
        try:
            LIBC = cdll.LoadLibrary("libc.dylib")
        except OSError:
            # On OS X El Capitan, the above doesn't work for some reason and we
            # have to explicitly mention the path.
            # See: https://github.com/ffi/ffi/issues/461
            LIBC = cdll.LoadLibrary("/usr/lib/libc.dylib")


def get_proc_info(pid):
    """
    Use sysctl to retrieve process info.
    """
    # Ensure that we have the DLL loaded.
    _init()

    # Request the length of the process data.
    mib = (c_uint * 4)(CTL_KERN, KERN_PROC, KERN_PROC_PID, pid)
    oldlen = c_ulong()
    oldlenp = pointer(oldlen)
    r = LIBC.sysctl(mib, len(mib), None, oldlenp, None, 0)
    if r:
        return None

    # Request the process data.
    reslen = oldlen.value
    old = (c_ubyte * reslen)()
    r = LIBC.sysctl(mib, len(mib), old, oldlenp, None, 0)
    if r:
        return None
    # assert oldlen.value <= reslen

    return old[:reslen]


def get_proc_argv0(pid):
    """
    The program's `argv[0]`, as Linux reads it from /proc/<pid>/cmdline,
    or None. `KERN_PROCARGS2` gives `argc` (4 bytes), the exec path, NULs
    to pad it, then the arguments.
    """
    _init()
    mib = (c_int * 3)(CTL_KERN, KERN_PROCARGS2, pid)
    size = c_size_t()
    if LIBC.sysctl(mib, len(mib), None, byref(size), None, 0):
        return None
    buffer = (c_char * size.value)()
    if LIBC.sysctl(mib, len(mib), buffer, byref(size), None, 0):
        return None
    after_path = buffer.raw[4 : size.value].partition(b"\0")[2]
    argv0 = after_path.lstrip(b"\0").partition(b"\0")[0]
    return os.fsdecode(argv0) or None


def get_proc_name(pid):
    """
    The name of a process: its `argv[0]`, as on Linux. `p_comm` only when
    the arguments cannot be read: it names the file the kernel resolved,
    so nix's `sleep`, a link to the one `coreutils`, reads `coreutils`.
    Lillecarl/pyterm#1125.
    """
    argv0 = get_proc_argv0(pid)
    if argv0:
        return argv0
    proc_kinfo = get_proc_info(pid)
    if not proc_kinfo:
        return None

    p_comm_range = proc_kinfo[P_COMM_OFFSET : P_COMM_OFFSET + MAXCOMLEN + 1]
    p_comm_raw = "".join(chr(c) for c in p_comm_range)
    p_comm = p_comm_raw.split("\0", 1)[0]

    return p_comm


# /usr/include/sys/proc_info.h: `proc_pidinfo` fills a
# `struct proc_vnodepathinfo` for this flavor, the current directory
# first. Each half is a `struct vnode_info` (152 bytes) and then the
# path, MAXPATHLEN bytes long.
PROC_PIDVNODEPATHINFO = 9
VNODE_INFO_SIZE = 152
MAXPATHLEN = 1024


def get_proc_cwd(pid):
    """
    The working directory of a process, or None. macOS keeps it behind
    `proc_pidinfo`, where Linux has /proc/<pid>/cwd.
    """
    _init()
    size = 2 * (VNODE_INFO_SIZE + MAXPATHLEN)
    info = (c_ubyte * size)()
    LIBC.proc_pidinfo.argtypes = [c_int, c_int, c_uint64, c_void_p, c_int]
    got = LIBC.proc_pidinfo(pid, PROC_PIDVNODEPATHINFO, 0, info, size)
    if got < size:
        return None
    path = bytes(info[VNODE_INFO_SIZE : VNODE_INFO_SIZE + MAXPATHLEN]).split(b"\0", 1)[0]
    return os.fsdecode(path) or None
