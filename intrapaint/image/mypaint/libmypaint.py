"""Low-level wrapper for the libmypaint library, which `init_libmypaint` loads once at startup."""
import os
from ctypes import CFUNCTYPE, POINTER, Structure, c_int, c_void_p, c_float, c_double, c_char_p, c_uint16, CDLL, cdll
from ctypes.util import find_library
from typing import TypeAlias

from intrapaint.config.application_config import AppConfig
from intrapaint.util.platform_tag import PLATFORM_TAG
from intrapaint.util.shared_constants import RESOURCE_ROOT

# constants and basic typedefs:
c_float_p = POINTER(c_float)
c_uint16_p = POINTER(c_uint16)
RECTANGLE_BUF_SIZE = 100  # Paint operation rectangle buffer size.
NUM_BBOXES_DEFAULT = 32  # Tiled surface default bounding box count.
TILE_DIM = 64  # Tiled surface x/y resolution
LIBRARY_NAME = 'mypaint'  # For the ctypes.util.find_library function
# The libmypaint build IntraPaint bundles and is tested against. The PyInstaller specs copy it to the same path.
BUNDLED_LIBRARY_DIR = os.path.join(RESOURCE_ROOT, 'lib', PLATFORM_TAG)


# Rectangles:


class MyPaintRectangle(Structure):
    """Basic rectangle data structure."""
    _fields_ = [
        ('x', c_int),
        ('y', c_int),
        ('width', c_int),
        ('height', c_int)
    ]


RectangleBuffer = MyPaintRectangle * RECTANGLE_BUF_SIZE


class MyPaintRectangles(Structure):
    """Internal rectangle data buffer, needs to be provided when drawing operations finish."""
    _fields_ = [
        ('num_rectangles', c_int),
        ('rectangles', POINTER(MyPaintRectangle))
    ]


# Surface:
SurfacePtr: TypeAlias = c_void_p

MyPaintSurfaceDrawDabFunction = CFUNCTYPE(c_int, SurfacePtr, c_float, c_float,  # (self, x, y
                                          c_float, c_float, c_float, c_float,  # radius, r, g, b
                                          c_float, c_float, c_float,  # opaque, hardness, softness
                                          c_float, c_float, c_float,  # alpha eraser, aspect ratio, angle
                                          c_float, c_float, c_float,  # lock alpha, colorize, posterize
                                          c_float, c_float)  # posterize_num, paint)

MyPaintSurfaceGetColorFunction = CFUNCTYPE(None, SurfacePtr, c_float, c_float, c_float,  # (self, x, y, radius
                                           c_float_p, c_float_p, c_float_p, c_float_p, c_float)  # r, g, b, a, paint)

MyPaintSurfaceBeginAtomicFunction = CFUNCTYPE(None, SurfacePtr)  # (self)

MyPaintSurfaceEndAtomicFunction = CFUNCTYPE(None, SurfacePtr, POINTER(MyPaintRectangles))  # (self, rectangle buffer)

MyPaintSurfaceDestroyFunction = CFUNCTYPE(None, SurfacePtr)  # (self)

MyPaintSurfaceSavePngFunction = CFUNCTYPE(None, SurfacePtr, c_char_p, c_int, c_int,  # (self, path, x, y,
                                          c_int, c_int)  # width, height)


class MyPaintSurface(Structure):
    """Struct used by libMyPaint to represent a drawing surface."""
    _fields_ = [
        ('draw_dab', MyPaintSurfaceDrawDabFunction),
        ('get_color', MyPaintSurfaceGetColorFunction),
        ('begin_atomic', MyPaintSurfaceBeginAtomicFunction),
        ('end_atomic', MyPaintSurfaceEndAtomicFunction),
        ('destroy', MyPaintSurfaceDestroyFunction),
        ('save_png', MyPaintSurfaceSavePngFunction)
    ]


# noinspection SpellCheckingInspection
class MyPaintTileRequest(Structure):
    """Struct provided when libMyPaint requests tile data."""
    _fields_ = [
        ('tx', c_int),
        ('ty', c_int),
        ('readonly', c_int),
        ('buffer', c_uint16_p),
        ('context', c_void_p),
        ('thread_id', c_int),
        ('mipmap_level', c_int)
    ]


request_ptr = POINTER(MyPaintTileRequest)

MyPaintTileRequestStartFunction = CFUNCTYPE(None, SurfacePtr, request_ptr)

MyPaintTileRequestEndFunction = CFUNCTYPE(None, SurfacePtr, request_ptr)

MyPaintTiledSurfaceAreaChanged = CFUNCTYPE(None, SurfacePtr, c_int, c_int, c_int, c_int)  # (self, x, y, w, h)


# Tiled surface:
class MyPaintTiledSurface(Structure):
    """Struct used by libMyPaint to represent a tiled drawing surface."""
    _fields_ = [
        ('parent', MyPaintSurface),
        ('tile_request_start', MyPaintTileRequestStartFunction),
        ('tile_request_end', MyPaintTileRequestEndFunction),
        ('operation_queue', c_void_p),
        ('num_bboxes', c_int),
        ('num_bboxes_dirtied', c_int),
        ('bboxes', c_void_p),
        ('default_boxes', MyPaintRectangle * NUM_BBOXES_DEFAULT),
        ('threadsave_tile_requests', c_int),
        ('tile_size', c_int)
    ]


# noinspection PyTypeChecker
TilePixelBuffer = c_uint16 * 4 * TILE_DIM * TILE_DIM


# Brush settings:
class MyPaintBrushSettingInfo(Structure):
    """Struct used by libMyPaint to define a brush setting."""
    _fields_ = [
        ('cname', c_char_p),
        ('name', c_char_p),
        ('constant', c_int),
        ('min', c_float),
        ('def', c_float),
        ('max', c_float),
        ('tooltip', c_char_p)
    ]


def _load_from_dir(library_dir: str) -> CDLL:
    """Loads the one file in library_dir whose name contains "mypaint", after loading every other file there.

    The other files are taken to be its dependencies, so they load first in case the system loader can't find them.
    """
    if not os.path.isdir(library_dir):
        raise OSError(f'{library_dir} does not exist')
    if os.name == 'nt':
        os.add_dll_directory(os.path.abspath(library_dir))
    mypaint_lib_path = ''
    for lib_file in sorted(os.listdir(library_dir)):
        file_path = os.path.join(library_dir, lib_file)
        if not os.path.isfile(file_path):
            continue
        if 'mypaint' in lib_file.lower():
            mypaint_lib_path = file_path
        else:
            cdll.LoadLibrary(file_path)
    if mypaint_lib_path == '':
        raise OSError(f'no file in {library_dir} has a name that includes "mypaint" (e.g. libmypaint.dll, '
                      'libmypaint.so)')
    return cdll.LoadLibrary(mypaint_lib_path)


def load_libmypaint(user_library_dir: str) -> CDLL:
    """Returns a libmypaint library instance with function types defined.

    Tries, in order: the bundled build in BUNDLED_LIBRARY_DIR, `user_library_dir` unless it is empty, then a system
    libmypaint found by ctypes.util.find_library. Raises ImportError naming every attempt if none load.
    """
    errors: list[str] = []
    lib: CDLL | None = None
    for library_dir in (BUNDLED_LIBRARY_DIR, user_library_dir):
        if library_dir == '':
            continue
        try:
            lib = _load_from_dir(library_dir)
            break
        except OSError as err:
            errors.append(f'{library_dir}: {err}')
    if lib is None:
        system_library = find_library(LIBRARY_NAME)
        if system_library is None:
            errors.append(f'no system {LIBRARY_NAME} library found')
        else:
            try:
                lib = CDLL(system_library)
            except OSError as err:
                errors.append(f'{system_library}: {err}')
    if lib is None:
        raise ImportError(f'Failed to load the {LIBRARY_NAME} library: ' + '; '.join(errors))
    # Brush functions:
    lib.mypaint_brush_new.restype = c_void_p
    lib.mypaint_brush_new.argtypes = []
    lib.mypaint_brush_unref.restype = None
    lib.mypaint_brush_unref.argtypes = [c_void_p]  # (brush)
    lib.mypaint_brush_from_defaults.restype = None
    lib.mypaint_brush_from_defaults.argtypes = [c_void_p]
    lib.mypaint_brush_from_string.restype = int
    lib.mypaint_brush_from_string.argtypes = [c_void_p, c_char_p]
    lib.mypaint_brush_reset.restype = None
    lib.mypaint_brush_reset.argtypes = [c_void_p]  # (brush)
    lib.mypaint_brush_new_stroke.restype = None
    lib.mypaint_brush_new_stroke.argtypes = [c_void_p]  # (brush)
    # The 8-argument form every libmypaint 1.x release exports. The view zoom, view rotation, barrel rotation and
    # linear inputs exist only on the `mypaint_brush_stroke_to_2` functions, which take a MyPaintSurface2.
    lib.mypaint_brush_stroke_to.restype = c_int
    lib.mypaint_brush_stroke_to.argtypes = [c_void_p, SurfacePtr,  # brush, surface,
                                            c_float, c_float,  # x, y
                                            c_float, c_float, c_float,  # pressure, x_tilt, y_tilt
                                            c_double]  # dtime
    lib.mypaint_brush_get_base_value.restype = c_float
    lib.mypaint_brush_get_base_value.argtypes = [c_void_p, c_int]  # (brush, setting ID)
    lib.mypaint_brush_set_base_value.restype = None
    lib.mypaint_brush_set_base_value.argtypes = [c_void_p, c_int, c_float]  # (brush, setting ID, value)
    lib.mypaint_brush_get_mapping_n.restype = c_int
    lib.mypaint_brush_get_mapping_n.argtypes = [c_void_p, c_int, c_int]  # (brush, setting ID, input ID)
    lib.mypaint_brush_get_mapping_point.restype = None
    lib.mypaint_brush_get_mapping_point.argtypes = [c_void_p, c_int, c_int, c_int,  # brush, setting, input, index,
                                                    POINTER(c_float), POINTER(c_float)]  # x out, y out
    lib.mypaint_brush_set_mapping_point.restype = None
    lib.mypaint_brush_set_mapping_point.argtypes = [c_void_p, c_int, c_int, c_int,  # brush, setting, input, index,
                                                    c_float, c_float]  # x, y
    lib.mypaint_brush_input_from_cname.restype = c_int
    lib.mypaint_brush_input_from_cname.argtypes = [c_char_p]

    # Brush settings:
    lib.mypaint_brush_setting_info.restype = POINTER(MyPaintBrushSettingInfo)
    lib.mypaint_brush_setting_info.argtypes = [c_int]
    lib.mypaint_brush_setting_info_get_name.restype = c_char_p
    lib.mypaint_brush_setting_info_get_name.argtypes = [POINTER(MyPaintBrushSettingInfo)]
    lib.mypaint_brush_setting_info_get_tooltip.restype = c_char_p
    lib.mypaint_brush_setting_info_get_tooltip.argtypes = [POINTER(MyPaintBrushSettingInfo)]
    lib.mypaint_brush_setting_from_cname.restype = c_int
    lib.mypaint_brush_setting_from_cname.argtypes = [c_char_p]

    # Surface functions:
    lib.mypaint_surface_begin_atomic.restype = None
    lib.mypaint_surface_begin_atomic.argtypes = [SurfacePtr]
    lib.mypaint_surface_end_atomic.restype = None
    lib.mypaint_surface_end_atomic.argtypes = [SurfacePtr, POINTER(MyPaintRectangles)]
    return lib


# The result of `init_libmypaint`: the loaded library, or the message of the ImportError loading it raised. Empty until
# it runs. The message is kept without the exception, whose traceback would hold the caller's frames.
_loaded: list[CDLL | str] = []


def init_libmypaint(app_config: AppConfig) -> None:
    """Loads libmypaint for `libmypaint`, looking in `app_config`'s LIBMYPAINT_LIBRARY_DIR after the bundled build.

    Call it once, before importing any module that uses the library: `mypaint_brush` reads the library's setting table
    when it is imported. A failed load is kept, not raised, so a later import fails and an optional import such as the
    MyPaint brush tool is left out. Later calls do nothing.
    """
    if len(_loaded) > 0:
        return
    try:
        _loaded.append(load_libmypaint(app_config.get(AppConfig.LIBMYPAINT_LIBRARY_DIR)))
    except ImportError as err:
        _loaded.append(str(err))


def libmypaint() -> CDLL:
    """Returns the library `init_libmypaint` loaded.

    Raises the ImportError the load raised if it failed, and RuntimeError if `init_libmypaint` hasn't run.
    """
    if len(_loaded) == 0:
        raise RuntimeError('libmypaint was used before init_libmypaint loaded it')
    loaded = _loaded[0]
    if isinstance(loaded, str):
        raise ImportError(loaded)
    return loaded
