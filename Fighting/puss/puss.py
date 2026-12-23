# =============================================================================
#  PUSS IN BOOTS - 3D Adventure Game
#  Engine: Ursina (Python)
#  3-Panel Character Selection UI with Live 3D Rotating Preview
# =============================================================================

import os
import sys
import uuid
from pathlib import Path
from ursina import *
import math
import random
import json
import queue
import socket
import threading
import time as system_time

# =============================================================================
# APP INITIALIZATION
# =============================================================================
# GLBs are in the same folder as puss.py
current_dir = Path(os.path.dirname(os.path.abspath(__file__)))
application.asset_folder = current_dir
_glb_dir = current_dir

app = Ursina(title="Puss in Boots - 3D Adventure", borderless=False, vsync=True)

# Performance & Render Optimizations
window.fps_counter.enabled      = True
window.entity_counter.enabled   = True
window.collider_counter.enabled = False
window.exit_button.visible      = True
# Clear sticky WindowProperties origin/size so moving or resizing the window won't snap back
window.clearOrigin()
window.clearSize()

# Camera optimization: Tight clip plane for maximum framerate & zero rendering waste
camera.clip_plane_far  = 75.0
camera.clip_plane_near = 0.2

# =============================================================================
# ASSET RESOLUTION & BACKGROUND BATTLE MUSIC
# =============================================================================
def _find_asset_path(filename):
    """Resolve an asset path across the game folder, assets/, and parent directories."""
    raw = Path(filename)
    candidates = [
        current_dir / raw,
        current_dir / 'assets' / raw.name,
        current_dir.parent / raw,
        current_dir.parent / 'assets' / raw.name,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _safe_load_audio(filename):
    """Safely load an audio clip without crashing on missing or unsupported files."""
    candidate = _find_asset_path(filename)
    if candidate is None:
        print(f'[audio] Missing optional audio file: {filename}')
        return None
    try:
        return Audio(candidate, loop=False, autoplay=False)
    except Exception as _e:
        print(f'[audio] Could not load {candidate}: {_e}')
        return None


def _safe_tex(filename, fallback='white_cube'):
    """Safely load a texture with a fallback so missing PNGs never spam or crash."""
    candidate = _find_asset_path(filename)
    if candidate is not None:
        try:
            tex = load_texture(candidate.name, folder=candidate.parent)
            if tex:
                return tex
        except Exception as _e:
            print(f'[texture] Could not load {candidate}: {_e}')
    return fallback


def _safe_model(filename, fallback='cube'):
    """Safely load a 3D model/GLB so missing assets fall back cleanly."""
    candidate = _find_asset_path(filename)
    if candidate is not None:
        try:
            model = load_model(candidate.name, folder=candidate.parent)
            if model:
                return model
        except Exception:
            pass
    return filename if _find_asset_path(filename) is not None else fallback


bg_music = None
for _music_name in ('battlesong.mp3', 'battlesong.ogg', 'battlesong.wav'):
    _music_path = _find_asset_path(_music_name)
    if _music_path is not None:
        try:
            bg_music = Audio(_music_path, loop=True, autoplay=True, volume=0.30, ignore_paused=True)
            break
        except Exception as _e:
            print(f'[audio] Could not load {_music_name}: {_e}')

# =============================================================================
# GLOBAL GAME STATE & STATS
# =============================================================================
game_state          = 'main_menu'
game_mode           = 'pve'
match_id            = uuid.uuid4().hex[:12]
game_over_ui_elems  = []            # Game over UI tracking for clean reset
player              = None          # Active player entity (root pivot)
weapon_arm          = None          # Right arm entity / pivot (or mouth stick pivot)
arm_left            = None          # Left arm entity / pivot (or head pivot)
leg_left            = None          # Left leg pivot (or front-left leg)
leg_right           = None          # Right leg pivot (or front-right leg)
leg_back_l          = None          # Back-left leg pivot (for Perrito quadruped)
leg_back_r          = None          # Back-right leg pivot (for Perrito quadruped)
tail_entity         = None          # Tail pivot (for Perrito wagging)
body_entity         = None          # Torso entity for sprint lean
weapon_entity       = None          # Main weapon mesh


def _entity_alive(ent):
    """Return True if an Ursina entity exists and has not been destroyed."""
    if ent is None:
        return False
    if getattr(ent, '_destroyed', False):
        return False
    try:
        _ = ent.position
        return True
    except Exception:
        return False


def deep_destroy(ent):
    """Recursively destroys all child entities and shapes to eliminate memory leaks and lag."""
    if not ent:
        return
    try:
        for child in list(ent.children):
            deep_destroy(child)
    except Exception:
        pass
    try:
        destroy(ent)
    except Exception:
        pass


# Combat & Stats
player_hp           = 100.0
player_max_hp       = 100.0
player_damage       = 5.0           # 5% for Puss/Kitty, 15% for Death
is_blocking         = False
is_attacking        = False
walk_time           = 0.0
dash_cooldown       = 0.0
DASH_COOLDOWN       = 1.0
DASH_FORCE          = 10.0          # Snappy, athletic dash
BASE_SPEED          = 6.0           # Increased equally for fast, fluid combat (was 4.0)
SPRINT_MULT         = 2.0
y_velocity          = 0.0
is_grounded         = True
GRAVITY             = 23.0
JUMP_FORCE          = 8.0
camera_pivot        = None
selection_ui        = []
selected_char       = 'puss'

# Pause menu state
is_paused           = False
pause_ui_elems      = []        # holds every entity/text in the pause overlay
kills_count         = 0
menu_ui             = []
menu_camera_pivot   = None
menu_status_text    = None
menu_join_address   = ''
mouse_sensitivity   = 40
CONTROL_DEFAULTS = {
    'forward': 'w',
    'backward': 's',
    'left': 'a',
    'right': 'd',
    'sprint': 'left control',
    'jump': 'space',
    'attack': 'left mouse down',
    'block': 'right mouse down',
    'dash': 'shift',
    'ability': 'e',
    'ability2': 'q',
    'ult': 'x',
}
controls = CONTROL_DEFAULTS.copy()
control_capture_action = None
control_button_refs = {}
cheat_panel_open = False
cheat_code_input = ''
cheat_panel_status = ''
cheat_input_focused = False
cheat_panel_ui = []
cheat_panel_input_entity = None
cheat_panel_status_entity = None
cheat_panel_submit_callback = None
pending_cheats = set()
match_cheats = set()
training_dummy      = None
network_status_label = None
remote_player       = None
remote_player_data  = None
remote_player_char  = None
remote_player_walk_time = 0.0
remote_hp_bar_fill  = None
remote_name_tag     = None
remote_fear_label    = None
host_start_button   = None
network_role        = None
network_connected   = False
network_server_socket = None
network_connection_socket = None
network_events      = queue.Queue()
network_running     = threading.Event()
network_generation  = 0
network_snapshot_lock = threading.Lock()
network_local_snapshot = {
    'match_id': match_id,
    'x': 0.0, 'y': 0.0, 'z': 0.0, 'yaw': 0.0, 'attack_seq': 0, 'attack_step': 0,
    'char': 'puss', 'moving': False, 'sprinting': False, 'blocking': False, 'hp': 100.0,
}
network_remote_snapshot = None
network_attack_sequence = 0
network_attack_step = 0
remote_attack_sequence = 0
network_ult_sequence = 0
remote_ult_sequence = 0
network_cute_eyes_seq = 0
remote_cute_eyes_seq = 0
network_hit_seq = 0
remote_hit_seq = 0
network_last_hit = None
applied_hit_ids = set()
player_charmed_timer = 0.0
remote_invis_active = False
remote_gatita_active = False
remote_therapy_active = False
remote_therapy_ring = None
join_address_label = None
NETWORK_PORT        = 50007

# Hidden easter egg state
EASTER_EGG_SEQUENCE  = 'nukeyes'
easter_egg_progress  = 0
easter_egg_active    = False
easter_egg_escape_used = False
easter_egg_mouse_unlocked = False
easter_egg_map_ui    = []
easter_egg_player_marker = None
easter_egg_bot_markers = []
easter_egg_cursor    = None

# Bot Spawning
MAX_BOTS            = 3
active_bots         = []
bot_respawn_timer   = 0.0

# Selected character key in menu
selected_preview_key= 'puss'

# =============================================================================
# FLOATING ARENA PLATFORM & LIGHTING
# =============================================================================
PLATFORM_SIZE = 100.0
PLATFORM_HALF = PLATFORM_SIZE / 2.0   # 40.0 units from center to edge

# Main 3D Floating Battle Platform
ground = Entity(
    model         = 'cube',
    scale         = (PLATFORM_SIZE, 3, PLATFORM_SIZE),
    position      = (0, -1.5, 0),
    color         = color.rgb(60/255, 110/255, 50/255),
    texture       = 'grass',
    texture_scale = (20, 20),
    collider      = 'box'
)
# Rocky cliff underside of the floating battle island
ground_under = Entity(
    parent        = ground,
    model         = 'cube',
    scale         = (0.94, 2.0, 0.94),
    position      = (0, -1.2, 0),
    color         = color.rgb(55/255, 45/255, 40/255),
    texture       = 'white_cube',
    texture_scale = (10, 10),
)

sky = Sky(color=color.rgb(100/255, 160/255, 220/255))
AmbientLight(color=color.rgba(190/255, 190/255, 190/255, 255/255))
DirectionalLight(shadows=True, rotation=(45, -45, 0))

# =============================================================================
# PROCEDURAL CHARACTER BUILDERS
# =============================================================================

def build_puss(is_enemy=False):
    """Procedurally build Puss in Boots. If is_enemy=True, applies enemy styling."""
    root = Entity()

    body_col   = color.orange if not is_enemy else color.rgb(200/255, 90/255, 30/255)

    # --- Body (Torso & Chest Spheres) ---
    body = Entity(parent=root, model='sphere', color=body_col,
                  scale=(0.7, 0.85, 0.55), position=(0, 0.9, 0))
    Entity(parent=root, model='sphere', color=color.white if not is_enemy else color.rgb(210/255, 210/255, 210/255),
           scale=(0.38, 0.48, 0.22), position=(0, 0.95, 0.22))
    Entity(parent=root, model=Cylinder(), color=color.black,
           scale=(0.72, 0.08, 0.55), position=(0, 0.72, 0))

    # --- Head (3D Face Model only — Centered & Straightened) ---
    face = Entity(parent=root, model=_safe_model('pussface.glb', 'sphere'),
                  scale=1.15, position=(0.17, 1.65, 0.05), rotation=(0, 0, -10))
    if is_enemy:
        face.color = color.rgb(210/255, 110/255, 60/255)

    # --- Left Leg ---
    leg_l = Entity(parent=root, position=(-0.22, 0.7, 0))
    Entity(parent=leg_l, model='cube', color=body_col,
           scale=(0.28, 0.45, 0.28), position=(0, -0.23, 0))
    Entity(parent=leg_l, model='cube', color=color.black,
           scale=(0.3, 0.35, 0.3), position=(0, -0.5, 0))

    # --- Right Leg ---
    leg_r = Entity(parent=root, position=(0.22, 0.7, 0))
    Entity(parent=leg_r, model='cube', color=body_col,
           scale=(0.28, 0.45, 0.28), position=(0, -0.23, 0))
    Entity(parent=leg_r, model='cube', color=color.black,
           scale=(0.3, 0.35, 0.3), position=(0, -0.5, 0))

    # --- Left Arm ---
    arm_l = Entity(parent=root, position=(-0.48, 1.0, 0))
    Entity(parent=arm_l, model='cube', color=body_col,
           scale=(0.22, 0.5, 0.22), position=(0, 0, 0))

    # --- Right Arm & Rapier ---
    arm_r = Entity(parent=root, position=(0.48, 1.0, 0))
    Entity(parent=arm_r, model='cube', color=body_col,
           scale=(0.22, 0.5, 0.22), position=(0, 0, 0))
    Entity(parent=arm_r, model='sphere', color=body_col,
           scale=(0.2, 0.2, 0.2), position=(0, -0.25, 0.1))

    # Rapier Mesh
    Entity(parent=arm_r, model='cube', color=color.rgb(90/255, 55/255, 20/255),
           scale=(0.06, 0.06, 0.25), position=(0, -0.25, 0.08))
    Entity(parent=arm_r, model='cube', color=color.rgb(245/255, 195/255, 35/255),
           scale=(0.22, 0.22, 0.06), position=(0, -0.25, 0.22))
    Entity(parent=arm_r, model='sphere', color=color.rgb(245/255, 195/255, 35/255),
           scale=(0.1, 0.1, 0.1), position=(0, -0.25, -0.06))
    weapon = Entity(parent=arm_r, model='cube', color=color.rgb(225/255, 235/255, 245/255),
                    scale=(0.04, 0.04, 1.5), position=(0, -0.25, 1.0))
    Entity(parent=arm_r, model='cube', color=color.white,
           scale=(0.025, 0.025, 0.3), position=(0, -0.25, 1.85))

    return {
        'root': root,
        'weapon_arm': arm_r,
        'left_arm': arm_l,
        'leg_l': leg_l,
        'leg_r': leg_r,
        'body': body,
        'weapon': weapon,
    }


def build_kitty():
    """Procedurally build Kitty Softpaws from primitives."""
    root = Entity()

    body = Entity(parent=root, model='sphere', color=color.black,
                  scale=(0.65, 0.8, 0.52), position=(0, 0.9, 0))
    Entity(parent=root, model='sphere', color=color.white,
           scale=(0.32, 0.45, 0.20), position=(0, 0.96, 0.22))
    Entity(parent=root, model=Cylinder(), color=color.rgb(120/255, 80/255, 40/255),
           scale=(0.67, 0.07, 0.52), position=(0, 0.72, 0))

    Entity(parent=root, model=_safe_model('kittyface.glb', 'sphere'),
           scale=0.62, position=(0, 1.44, 0.04))

    Entity(parent=root, model='cube', color=color.dark_gray,
           scale=(0.1, 0.6, 0.1), position=(0, 0.8, -0.35), rotation=(40, 0, 0))

    leg_l = Entity(parent=root, position=(-0.2, 0.65, 0))
    Entity(parent=leg_l, model='cube', color=color.black,
           scale=(0.25, 0.42, 0.25), position=(0, -0.21, 0))
    Entity(parent=leg_l, model='sphere', color=color.white,
           scale=(0.22, 0.1, 0.22), position=(0, -0.43, 0))

    leg_r = Entity(parent=root, position=(0.2, 0.65, 0))
    Entity(parent=leg_r, model='cube', color=color.black,
           scale=(0.25, 0.42, 0.25), position=(0, -0.21, 0))
    Entity(parent=leg_r, model='sphere', color=color.white,
           scale=(0.22, 0.1, 0.22), position=(0, -0.43, 0))

    arm_l = Entity(parent=root, position=(-0.44, 1.0, 0))
    Entity(parent=arm_l, model='cube', color=color.black,
           scale=(0.2, 0.45, 0.2), position=(0, 0, 0))

    arm_r = Entity(parent=root, position=(0.44, 1.0, 0))
    Entity(parent=arm_r, model='cube', color=color.black,
           scale=(0.2, 0.45, 0.2), position=(0, 0, 0))
    Entity(parent=arm_r, model='sphere', color=color.white,
           scale=(0.18, 0.18, 0.18), position=(0, -0.22, 0.1))

    Entity(parent=arm_r, model='cube', color=color.rgb(80/255, 50/255, 20/255),
           scale=(0.05, 0.05, 0.22), position=(0, -0.22, 0.08))
    Entity(parent=arm_r, model='cube', color=color.rgb(180/255, 180/255, 190/255),
           scale=(0.2, 0.04, 0.04), position=(0, -0.22, 0.2))
    weapon = Entity(parent=arm_r, model='cube', color=color.rgb(215/255, 220/255, 230/255),
                    scale=(0.035, 0.035, 1.3), position=(0, -0.22, 0.88))
    Entity(parent=arm_r, model='cube', color=color.white,
           scale=(0.02, 0.02, 0.25), position=(0, -0.22, 1.6))

    return {
        'root': root,
        'weapon_arm': arm_r,
        'left_arm': arm_l,
        'leg_l': leg_l,
        'leg_r': leg_r,
        'body': body,
        'weapon': weapon,
    }


def build_death():
    """Procedurally build Death (The Wolf) - Large, tall, menacing boss anatomy."""
    root = Entity()

    Entity(parent=root, model='sphere', color=color.rgb(180/255, 180/255, 188/255),
           scale=(0.86, 0.54, 0.58), position=(0, 1.28, 0))
    Entity(parent=root, model=Cylinder(), color=color.rgb(55/255, 42/255, 32/255),
           scale=(0.88, 0.16, 0.58), position=(0, 1.08, 0))
    Entity(parent=root, model='cube', color=color.rgb(210/255, 175/255, 60/255),
           scale=(0.22, 0.18, 0.10), position=(0, 1.08, 0.29))

    chest = Entity(parent=root, model='sphere', color=color.rgb(215/255, 215/255, 222/255),
                   scale=(1.12, 0.76, 0.70), position=(0, 1.74, 0.02))
    Entity(parent=root, model='sphere', color=color.rgb(235/255, 235/255, 242/255),
           scale=(0.82, 0.54, 0.25), position=(0, 1.74, 0.30))
    Entity(parent=root, model='sphere', color=color.rgb(175/255, 175/255, 182/255),
           scale=(0.35, 0.56, 0.60), position=(-0.46, 1.72, 0.02))
    Entity(parent=root, model='sphere', color=color.rgb(175/255, 175/255, 182/255),
           scale=(0.35, 0.56, 0.60), position=(0.46, 1.72, 0.02))

    Entity(parent=root, model='cube', color=color.rgb(26/255, 26/255, 32/255),
           scale=(1.18, 1.60, 0.12), position=(0, 1.45, -0.36))
    Entity(parent=root, model='cube', color=color.rgb(26/255, 26/255, 32/255),
           scale=(0.12, 1.50, 0.72), position=(-0.60, 1.45, 0))
    Entity(parent=root, model='cube', color=color.rgb(26/255, 26/255, 32/255),
           scale=(0.12, 1.50, 0.72), position=(0.60, 1.45, 0))

    Entity(parent=root, model='sphere', color=color.rgb(205/255, 205/255, 212/255),
           scale=(0.54, 0.42, 0.54), position=(0, 2.18, 0))

    Entity(parent=root, model=_safe_model('deathface.glb', 'sphere'),
           scale=1.30, position=(-0.06, 2.49, 0.06), rotation=(0, -30, 0))

    Entity(parent=root, model='cube', color=color.rgb(220/255, 220/255, 228/255),
           scale=(0.16, 0.34, 0.08), position=(-0.28, 2.94, 0), rotation=(0, 0, -12))
    Entity(parent=root, model='cube', color=color.rgb(220/255, 220/255, 228/255),
           scale=(0.16, 0.34, 0.08), position=(0.28, 2.94, 0), rotation=(0, 0, 12))

    Entity(parent=root, model='plane', color=color.rgb(35/255, 35/255, 42/255),
           scale=(1.18, 1, 1.18), position=(0, 3.02, -0.05), rotation=(15, 0, 0), double_sided=True)
    Entity(parent=root, model='plane', color=color.rgb(40/255, 40/255, 48/255),
           scale=(1.08, 1, 0.58), position=(0, 2.99, 0.28), rotation=(-30, 0, 0), double_sided=True)
    Entity(parent=root, model='plane', color=color.rgb(32/255, 32/255, 38/255),
           scale=(1.08, 1, 0.94), position=(-0.54, 2.54, -0.05), rotation=(0, 0, -75), double_sided=True)
    Entity(parent=root, model='plane', color=color.rgb(32/255, 32/255, 38/255),
           scale=(1.08, 1, 0.94), position=(0.54, 2.54, -0.05), rotation=(0, 0, 75), double_sided=True)
    Entity(parent=root, model='plane', color=color.rgb(28/255, 28/255, 34/255),
           scale=(1.12, 1, 1.08), position=(0, 2.54, -0.54), rotation=(80, 0, 0), double_sided=True)

    leg_l = Entity(parent=root, position=(-0.28, 1.05, 0))
    Entity(parent=leg_l, model='cube', color=color.rgb(42/255, 42/255, 48/255),
           scale=(0.34, 0.52, 0.36), position=(0, -0.24, 0.02))
    Entity(parent=leg_l, model='cube', color=color.rgb(65/255, 65/255, 72/255),
           scale=(0.30, 0.44, 0.12), position=(0, -0.24, 0.18))
    Entity(parent=leg_l, model='cube', color=color.rgb(32/255, 32/255, 38/255),
           scale=(0.28, 0.48, 0.30), position=(0, -0.68, -0.04))
    Entity(parent=leg_l, model='cube', color=color.rgb(20/255, 20/255, 25/255),
           scale=(0.32, 0.14, 0.46), position=(0, -0.96, 0.08))
    Entity(parent=leg_l, model='cube', color=color.rgb(230/255, 230/255, 230/255),
           scale=(0.05, 0.06, 0.14), position=(-0.09, -0.98, 0.35))
    Entity(parent=leg_l, model='cube', color=color.rgb(230/255, 230/255, 230/255),
           scale=(0.05, 0.06, 0.16), position=(0, -0.98, 0.37))
    Entity(parent=leg_l, model='cube', color=color.rgb(230/255, 230/255, 230/255),
           scale=(0.05, 0.06, 0.14), position=(0.09, -0.98, 0.35))

    leg_r = Entity(parent=root, position=(0.28, 1.05, 0))
    Entity(parent=leg_r, model='cube', color=color.rgb(42/255, 42/255, 48/255),
           scale=(0.34, 0.52, 0.36), position=(0, -0.24, 0.02))
    Entity(parent=leg_r, model='cube', color=color.rgb(65/255, 65/255, 72/255),
           scale=(0.30, 0.44, 0.12), position=(0, -0.24, 0.18))
    Entity(parent=leg_r, model='cube', color=color.rgb(32/255, 32/255, 38/255),
           scale=(0.28, 0.48, 0.30), position=(0, -0.68, -0.04))
    Entity(parent=leg_r, model='cube', color=color.rgb(20/255, 20/255, 25/255),
           scale=(0.32, 0.14, 0.46), position=(0, -0.96, 0.08))
    Entity(parent=leg_r, model='cube', color=color.rgb(230/255, 230/255, 230/255),
           scale=(0.05, 0.06, 0.14), position=(-0.09, -0.98, 0.35))
    Entity(parent=leg_r, model='cube', color=color.rgb(230/255, 230/255, 230/255),
           scale=(0.05, 0.06, 0.16), position=(0, -0.98, 0.37))
    Entity(parent=leg_r, model='cube', color=color.rgb(230/255, 230/255, 230/255),
           scale=(0.05, 0.06, 0.14), position=(0.09, -0.98, 0.35))

    arm_l = Entity(parent=root, position=(-0.70, 1.82, 0))
    Entity(parent=arm_l, model='cube', color=color.rgb(215/255, 215/255, 222/255),
           scale=(0.26, 0.55, 0.26), position=(0, -0.22, 0))
    Entity(parent=arm_l, model='cube', color=color.rgb(195/255, 195/255, 202/255),
           scale=(0.24, 0.48, 0.24), position=(0, -0.62, 0.04))
    Entity(parent=arm_l, model='sphere', color=color.rgb(180/255, 180/255, 188/255),
           scale=(0.22, 0.22, 0.22), position=(0, -0.88, 0.1))
    Entity(parent=arm_l, model='cube', color=color.rgb(80/255, 50/255, 25/255),
           scale=(0.07, 0.42, 0.07), position=(0, -0.88, 0.1))
    Entity(parent=arm_l, model='cube', color=color.rgb(160/255, 160/255, 170/255),
           scale=(0.09, 0.06, 0.09), position=(0, -0.69, 0.1))
    Entity(parent=arm_l, model='cube', color=color.rgb(190/255, 195/255, 205/255),
           scale=(0.05, 0.05, 0.40), position=(0, -0.67, 0.28), rotation=(20, 0, 0))
    Entity(parent=arm_l, model='cube', color=color.rgb(210/255, 215/255, 230/255),
           scale=(0.045, 0.045, 0.52), position=(0, -0.48, 0.48), rotation=(-40, 25, 0))
    Entity(parent=arm_l, model='cube', color=color.rgb(225/255, 230/255, 245/255),
           scale=(0.04, 0.04, 0.48), position=(0.12, -0.25, 0.55), rotation=(-75, 55, 0))
    Entity(parent=arm_l, model='cube', color=color.white,
           scale=(0.03, 0.03, 0.40), position=(0.26, -0.06, 0.42), rotation=(-120, 80, 0))

    arm_r = Entity(parent=root, position=(0.70, 1.82, 0))
    Entity(parent=arm_r, model='cube', color=color.rgb(215/255, 215/255, 222/255),
           scale=(0.26, 0.55, 0.26), position=(0, -0.22, 0))
    Entity(parent=arm_r, model='cube', color=color.rgb(195/255, 195/255, 202/255),
           scale=(0.24, 0.48, 0.24), position=(0, -0.62, 0.04))
    Entity(parent=arm_r, model='sphere', color=color.rgb(180/255, 180/255, 188/255),
           scale=(0.22, 0.22, 0.22), position=(0, -0.88, 0.1))
    Entity(parent=arm_r, model='cube', color=color.rgb(80/255, 50/255, 25/255),
           scale=(0.07, 0.42, 0.07), position=(0, -0.88, 0.1))
    Entity(parent=arm_r, model='cube', color=color.rgb(160/255, 160/255, 170/255),
           scale=(0.09, 0.06, 0.09), position=(0, -0.69, 0.1))
    Entity(parent=arm_r, model='cube', color=color.rgb(190/255, 195/255, 205/255),
           scale=(0.05, 0.05, 0.40), position=(0, -0.67, 0.28), rotation=(20, 0, 0))
    weapon = Entity(parent=arm_r, model='cube', color=color.rgb(210/255, 215/255, 230/255),
                    scale=(0.045, 0.045, 0.52), position=(0, -0.48, 0.48), rotation=(-40, -25, 0))
    Entity(parent=arm_r, model='cube', color=color.rgb(225/255, 230/255, 245/255),
           scale=(0.04, 0.04, 0.48), position=(-0.12, -0.25, 0.55), rotation=(-75, -55, 0))
    Entity(parent=arm_r, model='cube', color=color.white,
           scale=(0.03, 0.03, 0.40), position=(-0.26, -0.06, 0.42), rotation=(-120, -80, 0))

    root.scale = Vec3(1.35, 1.45, 1.35)

    return {
        'root': root,
        'weapon_arm': arm_r,
        'left_arm': arm_l,
        'leg_l': leg_l,
        'leg_r': leg_r,
        'body': chest,
        'weapon': weapon,
    }


def build_perrito():
    """Procedurally build Perrito (The Therapy Dog from The Last Wish)."""
    root = Entity()
    root.scale = Vec3(0.95, 0.95, 0.95)

    C_TAN          = color.rgb(225/255, 185/255, 135/255)
    C_WHITE        = color.rgb(250/255, 246/255, 240/255)
    C_TEAL_SWEATER = color.rgb(55/255, 140/255, 150/255)
    C_STICK        = color.rgb(130/255, 75/255, 35/255)

    body = Entity(parent=root, position=(0, 0.45, 0))
    Entity(parent=body, model='sphere', color=C_TEAL_SWEATER, scale=(0.44, 0.40, 0.72))
    Entity(parent=body, model='sphere', color=C_WHITE, scale=(0.40, 0.38, 0.16), position=(0, 0.08, 0.32))
    Entity(parent=body, model=Cylinder(), color=color.rgb(45/255, 120/255, 130/255), scale=(0.46, 0.05, 0.70), position=(0, -0.02, 0))

    tail_pivot = Entity(parent=root, position=(0, 0.52, -0.36), rotation=(35, 0, 0))
    Entity(parent=tail_pivot, model='cube', color=C_TAN, scale=(0.07, 0.28, 0.07), position=(0, 0.12, 0), rotation=(15, 0, 0))
    Entity(parent=tail_pivot, model='sphere', color=C_WHITE, scale=(0.10, 0.10, 0.10), position=(0, 0.26, 0.04))

    leg_fl = Entity(parent=root, position=(-0.16, 0.32, 0.24))
    Entity(parent=leg_fl, model='cube', color=C_TEAL_SWEATER, scale=(0.12, 0.16, 0.12), position=(0, -0.06, 0))
    Entity(parent=leg_fl, model='cube', color=C_TAN, scale=(0.10, 0.22, 0.10), position=(0, -0.22, 0))
    Entity(parent=leg_fl, model='sphere', color=C_WHITE, scale=(0.12, 0.08, 0.14), position=(0, -0.32, 0.03))

    leg_fr = Entity(parent=root, position=(0.16, 0.32, 0.24))
    Entity(parent=leg_fr, model='cube', color=C_TEAL_SWEATER, scale=(0.12, 0.16, 0.12), position=(0, -0.06, 0))
    Entity(parent=leg_fr, model='cube', color=C_TAN, scale=(0.10, 0.22, 0.10), position=(0, -0.22, 0))
    Entity(parent=leg_fr, model='sphere', color=C_WHITE, scale=(0.12, 0.08, 0.14), position=(0, -0.32, 0.03))

    leg_bl = Entity(parent=root, position=(-0.16, 0.32, -0.24))
    Entity(parent=leg_bl, model='cube', color=C_TAN, scale=(0.11, 0.28, 0.11), position=(0, -0.14, 0))
    Entity(parent=leg_bl, model='sphere', color=C_WHITE, scale=(0.12, 0.08, 0.14), position=(0, -0.28, 0.03))

    leg_br = Entity(parent=root, position=(0.16, 0.32, -0.24))
    Entity(parent=leg_br, model='cube', color=C_TAN, scale=(0.11, 0.28, 0.11), position=(0, -0.14, 0))
    Entity(parent=leg_br, model='sphere', color=C_WHITE, scale=(0.12, 0.08, 0.14), position=(0, -0.28, 0.03))

    head = Entity(parent=root, position=(0, 0.65, 0.28))
    Entity(parent=head, model=_safe_model('perritoface.glb', 'sphere'),
           scale=0.62, position=(0.08, 0, 0.04), rotation=(0, 0, -5))

    stick_pivot = Entity(parent=head, position=(0, -0.09, 0.32), rotation=(0, 0, 0))
    stick = Entity(parent=stick_pivot, model='cube', color=C_STICK,
                   scale=(1.18, 0.055, 0.055), position=(0.06, 0, 0))
    Entity(parent=stick_pivot, model='cube', color=color.rgb(175/255, 110/255, 55/255),
           scale=(0.28, 0.045, 0.045), position=(0.58, 0, 0))
    Entity(parent=stick_pivot, model='cube', color=color.rgb(90/255, 50/255, 22/255),
           scale=(0.065, 0.16, 0.065), position=(-0.24, 0, 0), rotation=(0, 0, 15))
    Entity(parent=stick_pivot, model='cube', color=color.rgb(80/255, 45/255, 20/255),
           scale=(0.20, 0.068, 0.068), position=(-0.36, 0, 0))

    return {
        'root': root,
        'weapon_arm': stick_pivot,
        'left_arm': head,
        'leg_l': leg_fl,
        'leg_r': leg_fr,
        'leg_bl': leg_bl,
        'leg_br': leg_br,
        'tail': tail_pivot,
        'body': body,
        'weapon': stick,
    }


# =============================================================================
# COMBAT FX: FORTNITE-STYLE DAMAGE NUMBERS
# =============================================================================

def spawn_damage_number(target_pos, amount, is_crit=False):
    """Fortnite-style Pop-up Damage Numbers (Yellow for regular, Red with ! for Crits)."""
    txt_str = f"{int(amount)}!" if is_crit else f"{int(amount)}"
    txt_col = color.rgb(255/255, 40/255, 40/255) if is_crit else color.rgb(255/255, 220/255, 30/255)
    base_scale = 2.4 if is_crit else 1.6

    offset = Vec3(random.uniform(-0.35, 0.35), 2.2 + random.uniform(0.0, 0.35), random.uniform(-0.35, 0.35))
    dmg_txt = Text(
        text=txt_str,
        position=target_pos + offset,
        color=txt_col,
        scale=base_scale,
        billboard=True,
        origin=(0, 0)
    )
    dmg_txt.animate_scale(base_scale * 1.35, duration=0.10, curve=curve.out_back)
    dmg_txt.animate_position(dmg_txt.position + Vec3(random.uniform(-0.25, 0.25), 0.95, 0), duration=0.45, curve=curve.out_quad)
    dmg_txt.fade_out(duration=0.35, delay=0.14)
    destroy(dmg_txt, delay=0.50)


def safe_blink(entity, blink_color=color.red, duration=0.12):
    """Safely flash visual 3D model parts without crashing on Text, HUD, or non-mesh children."""
    if not _entity_alive(entity) or not hasattr(entity, 'children'):
        return
    for child in entity.children:
        if isinstance(child, Text) or not _entity_alive(child):
            continue
        if hasattr(child, 'model') and child.model and hasattr(child, 'blink'):
            try:
                child.blink(blink_color, duration=duration)
            except Exception:
                pass


# =============================================================================
# ENEMY BOT CLASS (Puss Bots)
# =============================================================================

def _bot_alive(bot):
    return bot is not None and not bot.is_dead and _entity_alive(getattr(bot, 'root', None))


class PussBot:
    def __init__(self, position, training_dummy=False):
        self.data       = build_puss(is_enemy=True)
        self.root       = self.data['root']
        self.weapon_arm = self.data['weapon_arm']
        self.leg_l      = self.data['leg_l']
        self.leg_r      = self.data['leg_r']
        self.root.position = position

        self.hp         = 100.0
        self.max_hp     = 100.0
        self.speed      = 5.6
        self.attack_range = 2.4
        self.attack_cooldown = 1.3
        self.cooldown_timer = random.uniform(0.2, 0.8)
        self.is_attacking = False
        self.combo_step = 0
        self.walk_time  = random.uniform(0.0, 3.0)
        self.is_dead    = False
        self.training_dummy = training_dummy
        self.fear_label = None
        self.stun_timer = 0.0
        self.stun_label = None

        self.hp_bar_bg = Entity(parent=self.root, model='cube', color=color.black,
                                scale=(1.2, 0.12, 0.04), position=(0, 2.5, 0), billboard=True)
        self.hp_bar_fill = Entity(parent=self.hp_bar_bg, model='cube', color=color.red,
                                  scale=(0.96, 0.7, 1.0), position=(0, 0, -0.05))

    def update_ai(self, dt, target_pos):
        if self.is_dead or not _entity_alive(self.root) or self.training_dummy:
            return

        if self.stun_timer > 0:
            self.stun_timer = max(0.0, self.stun_timer - dt)
            self.is_attacking = False
            if self.leg_l: self.leg_l.rotation_x = lerp(self.leg_l.rotation_x, 0, dt * 10)
            if self.leg_r: self.leg_r.rotation_x = lerp(self.leg_r.rotation_x, 0, dt * 10)
            if not self.stun_label:
                self.stun_label = Text(
                    text="CHARMED!",
                    parent=self.root,
                    position=(0, 2.9, 0),
                    color=color.rgb(255/255, 130/255, 210/255),
                    scale=1.5,
                    billboard=True,
                    origin=(0, 0),
                )
            else:
                self.stun_label.visible = True
            return
        elif self.stun_label:
            self.stun_label.visible = False

        if selected_char == 'kitty' and shadow_remaining > 0:
            if self.leg_l: self.leg_l.rotation_x = lerp(self.leg_l.rotation_x, 0, dt * 10)
            if self.leg_r: self.leg_r.rotation_x = lerp(self.leg_r.rotation_x, 0, dt * 10)
            if self.cooldown_timer > 0:
                self.cooldown_timer -= dt
            return

        bot_on_platform = (abs(self.root.x) <= PLATFORM_HALF and abs(self.root.z) <= PLATFORM_HALF)
        if not bot_on_platform or self.root.y < -0.2:
            self.root.y -= GRAVITY * 0.9 * dt
            if self.root.y < -20.0:
                self.die()
            return

        diff = target_pos - self.root.position
        diff.y = 0
        dist = diff.length()

        is_fear = (selected_char == 'death' and _whistle_remaining > 0 and dist < WHISTLE_TERROR_RADIUS)

        if is_fear:
            inner_fear_zone = WHISTLE_TERROR_RADIUS * 0.60
            outer_slow_zone = WHISTLE_TERROR_RADIUS

            if dist <= inner_fear_zone:
                flee_dir = -diff.normalized() if dist > 0.01 else Vec3(0, 0, 1)
                next_x = self.root.x + flee_dir.x * 2.0
                next_z = self.root.z + flee_dir.z * 2.0
                if abs(next_x) > (PLATFORM_HALF - 2.0):
                    flee_dir.x = -flee_dir.x
                if abs(next_z) > (PLATFORM_HALF - 2.0):
                    flee_dir.z = -flee_dir.z
                if flee_dir.length() > 0.01:
                    flee_dir = flee_dir.normalized()

                target_rot_y = math.degrees(math.atan2(flee_dir.x, flee_dir.z))
                angle_diff = (target_rot_y - self.root.rotation_y + 180) % 360 - 180
                self.root.rotation_y += angle_diff * min(1.0, 14.0 * dt)

                panic_mult = lerp(1.65, 2.3, 1.0 - (dist / inner_fear_zone))
                self.root.position += flee_dir * self.speed * panic_mult * dt

                self.walk_time += dt * 22.0
                swing = math.sin(self.walk_time) * 32.0
                if self.leg_l: self.leg_l.rotation_x = swing
                if self.leg_r: self.leg_r.rotation_x = -swing

                shiver = math.sin(time.time() * 45.0) * 0.03
                self.root.x += shiver

                if not self.fear_label:
                    self.fear_label = Text(
                        text="FEAR!",
                        parent=self.root,
                        position=(0, 2.9, 0),
                        color=color.rgb(210/255, 60/255, 255/255),
                        scale=1.6,
                        billboard=True,
                        origin=(0, 0)
                    )
                else:
                    self.fear_label.visible = True
                    self.fear_label.y = 2.9 + math.sin(time.time() * 18.0) * 0.08

                self.is_attacking = False
                return
            else:
                outer_range = outer_slow_zone - inner_fear_zone
                slow_norm = clamp((dist - inner_fear_zone) / outer_range, 0.0, 1.0)
                slow_mult = lerp(0.30, 1.0, slow_norm)

                if dist > 0.01:
                    target_rot_y = math.degrees(math.atan2(diff.x, diff.z))
                    angle_diff = (target_rot_y - self.root.rotation_y + 180) % 360 - 180
                    self.root.rotation_y += angle_diff * min(1.0, 10.0 * dt)
                if dist > self.attack_range:
                    move_dir = diff.normalized()
                    self.root.position += move_dir * self.speed * slow_mult * dt
                    self.walk_time += dt * 13.0 * slow_mult
                    swing = math.sin(self.walk_time) * 22.0
                    if self.leg_l: self.leg_l.rotation_x = swing
                    if self.leg_r: self.leg_r.rotation_x = -swing

                if not self.fear_label:
                    self.fear_label = Text(
                        text="...",
                        parent=self.root,
                        position=(0, 2.9, 0),
                        color=color.rgb(200/255, 100/255, 255/255),
                        scale=1.2,
                        billboard=True,
                        origin=(0, 0)
                    )
                else:
                    self.fear_label.visible = True
                    self.fear_label.text = "..."
                    self.fear_label.color = color.rgb(200/255, 100/255, 255/255)
                if self.cooldown_timer > 0:
                    self.cooldown_timer -= dt
                return
        else:
            if self.fear_label:
                self.fear_label.visible = False

        if self.cooldown_timer > 0:
            self.cooldown_timer -= dt

        if dist > 0.01:
            target_rot_y = math.degrees(math.atan2(diff.x, diff.z))
            angle_diff = (target_rot_y - self.root.rotation_y + 180) % 360 - 180
            self.root.rotation_y += angle_diff * min(1.0, 10.0 * dt)

        if dist > self.attack_range:
            move_dir = diff.normalized()
            aura_slow = 0.60 if (selected_char == 'perrito' and therapy_remaining > 0 and dist <= THERAPY_RADIUS) else 1.0
            self.root.position += move_dir * self.speed * aura_slow * dt

            self.walk_time += dt * 13.0
            swing = math.sin(self.walk_time) * 22.0
            if self.leg_l: self.leg_l.rotation_x = swing
            if self.leg_r: self.leg_r.rotation_x = -swing
        else:
            if self.leg_l: self.leg_l.rotation_x = lerp(self.leg_l.rotation_x, 0, dt * 10)
            if self.leg_r: self.leg_r.rotation_x = lerp(self.leg_r.rotation_x, 0, dt * 10)

            if self.cooldown_timer <= 0 and not self.is_attacking:
                self.attack()

    def attack(self):
        self.is_attacking = True
        self.cooldown_timer = self.attack_cooldown
        step = self.combo_step
        self.combo_step = (self.combo_step + 1) % 3

        if self.weapon_arm and _entity_alive(self.root):
            if step == 0:
                self.weapon_arm.animate_rotation(Vec3(-5, 0, 0), duration=0.1, curve=curve.linear)
                self.weapon_arm.animate_position(Vec3(self.weapon_arm.x, self.weapon_arm.y, 0.62), duration=0.1)
            elif step == 1:
                self.weapon_arm.animate_rotation(Vec3(-20, -60, 35), duration=0.1, curve=curve.linear)
                self.weapon_arm.animate_position(Vec3(self.weapon_arm.x, self.weapon_arm.y, 0.30), duration=0.1)
            else:
                self.weapon_arm.animate_rotation(Vec3(-85, 15, -15), duration=0.1, curve=curve.linear)
                self.weapon_arm.animate_position(Vec3(self.weapon_arm.x, 1.22, 0.26), duration=0.1)

        invoke(self.hit_check, delay=0.12)
        invoke(self.reset_attack, delay=0.25)

    def reset_attack(self):
        if self.weapon_arm and not self.is_dead and _entity_alive(self.root):
            self.weapon_arm.animate_rotation(Vec3(0, 0, 0), duration=0.12, curve=curve.linear)
            self.weapon_arm.animate_position(Vec3(self.weapon_arm.x, 1.0, 0.0), duration=0.12)
        self.is_attacking = False

    def hit_check(self):
        if self.is_dead or not _entity_alive(self.root) or not _entity_alive(player) or game_state != 'playing':
            return
        if _ring_of_fire_active and self != _ring_of_fire_target:
            return

        diff = player.position - self.root.position
        diff.y = 0
        if diff.length() <= (self.attack_range + 0.6):
            apply_damage_to_player(5.0, attacker=self)

    def take_damage(self, amount, is_crit=False):
        if self.is_dead or not _entity_alive(self.root):
            return
        if self.training_dummy:
            safe_blink(self.root, color.yellow, duration=0.12)
            spawn_damage_number(self.root.position, amount, is_crit=is_crit)
            record_dummy_damage(amount)
            return
        self.hp -= amount
        safe_blink(self.root, color.red, duration=0.12)

        pct = max(0.0, self.hp / self.max_hp)
        if hasattr(self, 'hp_bar_fill') and _entity_alive(self.hp_bar_fill):
            self.hp_bar_fill.scale_x = max(0.01, pct * 0.96)
            self.hp_bar_fill.x = -(1.0 - pct) * 0.48

        spawn_damage_number(self.root.position, amount, is_crit=is_crit)

        if self.hp <= 0:
            self.die()

    def die(self):
        global kills_count
        self.is_dead = True
        kills_count += 1
        update_hud()

        if _entity_alive(self.root):
            self.root.animate_scale(Vec3(0.01, 0.01, 0.01), duration=0.3, curve=curve.linear)
            destroy(self.root, delay=0.35)


def spawn_bot():
    """Spawn a Puss Bot at a safe perimeter around player strictly within platform bounds at ground height y=0."""
    if not _entity_alive(player):
        return
    for _ in range(12):
        angle = random.uniform(0, math.pi * 2)
        dist  = random.uniform(14.0, 22.0)
        spawn_pos = Vec3(player.position.x + math.cos(angle) * dist, 0.0, player.position.z + math.sin(angle) * dist)
        if abs(spawn_pos.x) < (PLATFORM_HALF - 5.0) and abs(spawn_pos.z) < (PLATFORM_HALF - 5.0):
            bot = PussBot(spawn_pos)
            active_bots.append(bot)
            return
    rx = random.uniform(-PLATFORM_HALF + 8.0, PLATFORM_HALF - 8.0)
    rz = random.uniform(-PLATFORM_HALF + 8.0, PLATFORM_HALF - 8.0)
    bot = PussBot(Vec3(rx, 0.0, rz))
    active_bots.append(bot)


# =============================================================================
# MAIN MENU & MULTIPLAYER
# =============================================================================

def clear_menu_ui():
    global menu_status_text, join_address_label
    for elem in menu_ui:
        deep_destroy(elem)
    menu_ui.clear()
    menu_status_text = None
    join_address_label = None


def _begin_menu_page(title, subtitle):
    global menu_camera_pivot
    clear_menu_ui()
    camera.parent = scene
    if menu_camera_pivot:
        deep_destroy(menu_camera_pivot)
    menu_camera_pivot = Entity(position=(0, 0, 0))
    camera.clip_plane_far = 200
    camera.fov = 55
    camera.parent = menu_camera_pivot
    camera.position = (0, 56, -100)
    camera.rotation = (math.degrees(math.atan2(56, 100)), 0, 0)
    mouse.locked = False
    mouse.visible = True
    title_text = Text(
        parent=camera.ui, text=title, origin=(0, 0), scale=2.3,
        position=(0, 0.34), color=color.rgb(255/255, 205/255, 75/255),
    )
    subtitle_text = Text(
        parent=camera.ui, text=subtitle, origin=(0, 0), scale=0.95,
        position=(0, 0.27), color=color.rgb(220/255, 220/255, 230/255),
    )
    menu_ui.extend([title_text, subtitle_text])


def _menu_button(label, y_pos, callback, fill=None):
    btn = Button(
        parent=camera.ui, text=label,
        color=fill or color.rgb(105/255, 35/255, 38/255),
        highlight_color=color.rgb(190/255, 75/255, 55/255),
        text_color=color.white, scale=(0.34, 0.075), position=(0, y_pos),
        text_size=1.1,
    )
    btn.on_click = callback
    menu_ui.append(btn)
    return btn


def show_main_menu():
    global game_state
    game_state = 'main_menu'
    _clear_cheat_panel()
    _begin_menu_page('PUSS IN BOOTS', '3D BATTLE ARENA')
    _menu_button('PLAY', 0.10, show_play_menu, color.rgb(125/255, 42/255, 38/255))
    _menu_button('SETTINGS', -0.01, show_settings_menu, color.rgb(55/255, 72/255, 100/255))
    _menu_button('QUIT', -0.12, application.quit, color.rgb(75/255, 35/255, 40/255))
    secret_button = Button(
        parent=camera.ui, text='', color=color.rgb(0/255, 70/255, 25/255),
        highlight_color=color.rgb(0/255, 90/255, 30/255),
        scale=(0.045, 0.045), position=(0.82, -0.44),
    )
    secret_button.on_click = show_cheat_panel
    menu_ui.append(secret_button)


def show_play_menu():
    global game_state
    game_state = 'play_menu'
    _begin_menu_page('PLAY', 'Choose how you want to play')
    _menu_button('SINGLEPLAYER', 0.10, show_singleplayer_menu)
    _menu_button('MULTIPLAYER', -0.02, show_multiplayer_menu, color.rgb(45/255, 85/255, 115/255))
    _menu_button('BACK', -0.17, show_main_menu, color.rgb(55/255, 55/255, 65/255))


def show_singleplayer_menu():
    global game_state
    game_state = 'singleplayer_menu'
    _begin_menu_page('SINGLEPLAYER', 'Choose a game mode')
    _menu_button('TRAINING GROUNDS', 0.10, lambda: begin_character_selection('training'))
    _menu_button('PVE - FIGHT ENEMIES', -0.02, lambda: begin_character_selection('pve'))
    _menu_button('BACK', -0.17, show_play_menu, color.rgb(55/255, 55/255, 65/255))


def show_multiplayer_menu():
    global game_state
    game_state = 'multiplayer_menu'
    _begin_menu_page('MULTIPLAYER', 'Play over a local network (TCP port 50007)')
    _menu_button('HOST GAME', 0.10, show_host_menu)
    _menu_button('JOIN GAME', -0.02, show_join_menu, color.rgb(45/255, 85/255, 115/255))
    _menu_button('BACK', -0.17, show_play_menu, color.rgb(55/255, 55/255, 65/255))


def show_settings_menu():
    global game_state, control_capture_action, control_button_refs
    game_state = 'settings_menu'
    control_capture_action = None
    control_button_refs = {}
    _begin_menu_page('SETTINGS', 'Adjust mouse look and review controls')
    sensitivity_text = Text(
        parent=camera.ui, text='', origin=(0, 0), scale=1.0,
        position=(0, 0.12), color=color.white,
    )
    menu_ui.append(sensitivity_text)

    def refresh_sensitivity():
        sensitivity_text.text = f'Mouse sensitivity: {mouse_sensitivity}'

    def adjust_sensitivity(amount):
        global mouse_sensitivity
        mouse_sensitivity = clamp(mouse_sensitivity + amount, 10, 100)
        refresh_sensitivity()

    lower = _menu_button('-', -0.01, lambda: adjust_sensitivity(-5), color.rgb(55/255, 72/255, 100/255))
    higher = _menu_button('+', -0.01, lambda: adjust_sensitivity(5), color.rgb(55/255, 72/255, 100/255))
    lower.x = -0.12
    higher.x = 0.12
    lower.scale = (0.12, 0.07)
    higher.scale = (0.12, 0.07)
    controls_hint = Text(
        parent=camera.ui, text='Click a binding, press a key (Esc cancels). Resets when game closes.',
        origin=(0, 0), scale=0.7, position=(0, -0.075),
        color=color.rgb(210/255, 210/255, 220/255),
    )
    menu_ui.append(controls_hint)
    control_rows = (
        ('forward', 'Move forward'), ('backward', 'Move backward'),
        ('left', 'Move left'), ('right', 'Move right'),
        ('sprint', 'Sprint'), ('jump', 'Jump'), ('attack', 'Attack'),
        ('block', 'Block'), ('dash', 'Dash'),
        ('ability', 'Ability (E)'),
        ('ability2', '9 Lives (Puss/Kitty)'),
        ('ult', 'Ultimate (X)'),
    )
    for index, (action, label) in enumerate(control_rows):
        y_pos = -0.12 - index * 0.040
        action_label = Text(
            parent=camera.ui, text=label, origin=(-0.5, 0), scale=0.58,
            position=(-0.29, y_pos), color=color.white,
        )
        menu_ui.append(action_label)
        binding_btn = Button(
            parent=camera.ui, text='', color=color.rgb(55/255, 72/255, 100/255),
            highlight_color=color.rgb(90/255, 115/255, 150/255),
            text_color=color.white, scale=(0.22, 0.035), position=(0.24, y_pos),
            text_size=0.70,
        )
        binding_btn.on_click = lambda action=action: _begin_control_remap(action)
        control_button_refs[action] = binding_btn
        menu_ui.append(binding_btn)
    _refresh_control_buttons()
    refresh_sensitivity()
    back_button = _menu_button('BACK', 0.43, show_main_menu, color.rgb(55/255, 55/255, 65/255))
    back_button.x = 0.79
    back_button.scale = (0.18, 0.06)


def _format_control_binding(binding):
    return {
        'left mouse down': 'Mouse 1',
        'right mouse down': 'Mouse 2',
        'left control': 'Left Ctrl',
        'right control': 'Right Ctrl',
        'left shift': 'Left Shift',
        'right shift': 'Right Shift',
    }.get(binding, binding.upper())


def _refresh_control_buttons():
    for action, button in control_button_refs.items():
        if action == control_capture_action:
            button.text = 'PRESS A KEY...'
        else:
            button.text = _format_control_binding(controls[action])


def _begin_control_remap(action):
    global control_capture_action
    control_capture_action = action
    _refresh_control_buttons()


def _finish_control_remap(key):
    global control_capture_action
    if key == 'escape':
        control_capture_action = None
        _refresh_control_buttons()
        return
    if key.endswith(' up'):
        return
    binding = key.lower()
    if binding in controls.values():
        other_action = next(
            (action for action, value in controls.items()
             if value == binding and action != control_capture_action),
            None,
        )
        if other_action:
            controls[other_action] = controls[control_capture_action]
    controls[control_capture_action] = binding
    control_capture_action = None
    _refresh_control_buttons()


def _clear_cheat_panel():
    global cheat_panel_open, cheat_panel_input_entity, cheat_panel_status_entity
    global cheat_panel_submit_callback, cheat_input_focused
    was_open = cheat_panel_open
    for elem in cheat_panel_ui:
        deep_destroy(elem)
    cheat_panel_ui.clear()
    cheat_panel_open = False
    cheat_panel_input_entity = None
    cheat_panel_status_entity = None
    cheat_panel_submit_callback = None
    cheat_input_focused = False
    if was_open:
        show_main_menu()


def show_cheat_panel():
    global cheat_panel_open, cheat_code_input, cheat_panel_status
    global cheat_panel_input_entity, cheat_panel_status_entity
    global cheat_panel_submit_callback, cheat_input_focused
    if cheat_panel_open or game_state != 'main_menu':
        return
    cheat_panel_open = True
    clear_menu_ui()
    cheat_code_input = ''
    cheat_input_focused = False
    cheat_panel_status = 'Cheats apply to your next match.'

    backdrop = Entity(
        parent=camera.ui, model='quad', color=color.rgba(0, 0, 0, 190/255),
        scale=(2, 2), z=0.08,
    )
    panel = Entity(
        parent=camera.ui, model='quad',
        color=color.rgb(20/255, 24/255, 32/255),
        scale=(0.62, 0.46), position=(0, 0), z=0.07,
    )
    title = Text(
        parent=camera.ui, text='ADMIN PANEL', origin=(0, 0), scale=1.5,
        position=(0, 0.14), color=color.rgb(255/255, 205/255, 75/255), z=-0.1,
    )
    entry_hint = Text(
        parent=camera.ui, text='Enter access code', origin=(0, 0), scale=0.72,
        position=(0, 0.055), color=color.rgb(190/255, 195/255, 205/255), z=-0.1,
    )
    input_box = Button(
        parent=camera.ui, text='', color=color.rgb(45/255, 52/255, 65/255),
        highlight_color=color.rgb(60/255, 70/255, 88/255),
        text_color=color.white,
        scale=(0.48, 0.075), position=(0, -0.025), z=0.06,
    )
    input_box.on_click = focus_cheat_input
    input_text = Text(
        parent=camera.ui, text='', origin=(-0.5, 0), scale=0.85,
        position=(-0.22, -0.025), color=color.white, z=-0.1,
    )
    status_text = Text(
        parent=camera.ui, text=cheat_panel_status, origin=(0, 0), scale=0.68,
        position=(0, -0.105), color=color.rgb(130/255, 220/255, 150/255), z=-0.1,
    )
    cheat_panel_input_entity = input_text
    cheat_panel_status_entity = status_text

    def submit_cheat():
        global cheat_panel_status, cheat_code_input
        code = cheat_code_input.strip().lower()
        cheat_names = {
            'fearmeifudare': 'damage',
            'seehastalamurite': 'ultimate',
            'overrideactivatedsonicspeed': 'speed',
            'immoratility': 'immortal',
        }
        effect = cheat_names.get(code)
        if not effect:
            cheat_panel_status = 'Unknown cheat code.'
            status_text.color = color.rgb(255/255, 120/255, 100/255)
        elif effect == 'ultimate':
            pending_cheats.add(effect)
            cheat_panel_status = 'Saved for the future ultimate ability.'
        else:
            pending_cheats.add(effect)
            cheat_panel_status = 'Cheat activated for your next match.'
        cheat_code_input = ''
        input_text.text = '_' if cheat_input_focused else ''
        status_text.text = cheat_panel_status
        cheat_panel_status_entity.color = (
            color.rgb(255/255, 120/255, 100/255)
            if not effect else color.rgb(130/255, 220/255, 150/255)
        )

    submit_button = Button(
        parent=camera.ui, text='ACTIVATE', color=color.rgb(115/255, 45/255, 40/255),
        highlight_color=color.rgb(175/255, 70/255, 55/255),
        text_color=color.white, scale=(0.19, 0.065), position=(-0.13, -0.19), z=0.05,
    )
    submit_button.on_click = submit_cheat
    cheat_panel_submit_callback = submit_cheat
    close_button = Button(
        parent=camera.ui, text='CLOSE', color=color.rgb(55/255, 65/255, 80/255),
        highlight_color=color.rgb(85/255, 100/255, 125/255),
        text_color=color.white, scale=(0.19, 0.065), position=(0.13, -0.19), z=0.05,
    )
    close_button.on_click = _clear_cheat_panel
    cheat_panel_ui.extend([
        backdrop, panel, title, entry_hint, input_box, input_text, status_text,
        submit_button, close_button,
    ])
    input_text.text = cheat_code_input + '_'


def focus_cheat_input():
    global cheat_input_focused
    cheat_input_focused = True
    if cheat_panel_input_entity:
        cheat_panel_input_entity.text = cheat_code_input + '_'


def show_host_menu():
    global game_state, menu_status_text, host_start_button
    game_state = 'host_menu'
    _begin_menu_page('HOST GAME', 'Host a game for another player on your network')
    menu_status_text = Text(
        parent=camera.ui, text='Select Start Hosting to open a game on port 50007.',
        origin=(0, 0), scale=0.8, position=(0, 0.12), color=color.white,
    )
    menu_ui.append(menu_status_text)
    host_start_button = _menu_button('START HOSTING', -0.01, start_host_session)
    _menu_button('BACK', -0.17, leave_host_menu, color.rgb(55/255, 55/255, 65/255))


def show_join_menu():
    global game_state, menu_status_text, join_address_label, menu_join_address
    game_state = 'join_menu'
    _begin_menu_page('JOIN GAME', 'Enter the host computer IP address, then press Join')
    join_address_label = Text(
        parent=camera.ui, text='', origin=(0, 0), scale=1.05,
        position=(0, 0.12), color=color.rgb(255/255, 220/255, 120/255),
    )
    menu_ui.append(join_address_label)
    menu_status_text = Text(
        parent=camera.ui, text='For internet play, the host may need port forwarding.',
        origin=(0, 0), scale=0.72, position=(0, 0.055), color=color.white,
    )
    menu_ui.append(menu_status_text)
    _menu_button('JOIN', -0.04, connect_to_host, color.rgb(45/255, 85/255, 115/255))
    _menu_button('BACK', -0.17, leave_join_menu, color.rgb(55/255, 55/255, 65/255))
    _refresh_join_address()


def leave_host_menu():
    stop_network_session()
    show_multiplayer_menu()


def leave_join_menu():
    stop_network_session()
    show_multiplayer_menu()


def _refresh_join_address():
    if join_address_label:
        join_address_label.text = f'Host IP: {menu_join_address}_'


def begin_character_selection(mode):
    global game_mode, game_state
    game_mode = mode
    clear_menu_ui()
    game_state = 'selection'
    setup_selection_menu()


def _local_ip_address():
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(('8.8.8.8', 80))
        return probe.getsockname()[0]
    except OSError:
        return '127.0.0.1'
    finally:
        probe.close()


def stop_network_session():
    global network_server_socket, network_connection_socket
    global network_role, network_connected, network_remote_snapshot
    global network_attack_sequence, network_attack_step, remote_attack_sequence, network_generation
    global network_ult_sequence, remote_ult_sequence
    global network_cute_eyes_seq, remote_cute_eyes_seq, player_charmed_timer
    global remote_invis_active, remote_gatita_active, remote_therapy_active, remote_therapy_ring
    global network_hit_seq, remote_hit_seq, network_last_hit, applied_hit_ids
    network_running.clear()
    network_generation += 1
    for active_socket in (network_connection_socket, network_server_socket):
        if active_socket:
            try:
                active_socket.close()
            except OSError:
                pass
    network_connection_socket = None
    network_server_socket = None
    network_role = None
    network_connected = False
    network_remote_snapshot = None
    network_attack_sequence = 0
    network_attack_step = 0
    remote_attack_sequence = 0
    network_ult_sequence = 0
    remote_ult_sequence = 0
    network_cute_eyes_seq = 0
    remote_cute_eyes_seq = 0
    network_hit_seq = 0
    remote_hit_seq = 0
    network_last_hit = None
    applied_hit_ids.clear()
    player_charmed_timer = 0.0
    remote_invis_active = False
    remote_gatita_active = False
    remote_therapy_active = False
    if remote_therapy_ring:
        deep_destroy(remote_therapy_ring)
        remote_therapy_ring = None
    while True:
        try:
            network_events.get_nowait()
        except queue.Empty:
            break


def start_host_session():
    global network_server_socket, network_role, game_mode, menu_status_text
    stop_network_session()
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        server.bind(('0.0.0.0', NETWORK_PORT))
        server.listen(1)
        server.settimeout(0.5)
    except OSError as error:
        server.close()
        if menu_status_text:
            menu_status_text.text = f'Could not host: {error}'
        return

    network_server_socket = server
    network_role = 'host'
    game_mode = 'multiplayer'
    network_running.set()
    generation = network_generation
    threading.Thread(
        target=_host_network_worker, args=(server, generation), daemon=True,
    ).start()
    if menu_status_text:
        menu_status_text.text = (
            f'Share {_local_ip_address()}:{NETWORK_PORT} with your friend.\n'
            'Choose character to enter the arena.'
        )
    if host_start_button:
        host_start_button.text = 'CHOOSE CHARACTER'
        host_start_button.on_click = lambda: begin_character_selection('multiplayer')


def connect_to_host():
    global network_role, game_mode, menu_status_text
    address = menu_join_address.strip()
    if not address or any(char.isspace() for char in address):
        if menu_status_text:
            menu_status_text.text = 'Enter a valid host IP address.'
        return
    stop_network_session()
    network_role = 'client'
    game_mode = 'multiplayer'
    network_running.set()
    generation = network_generation
    if menu_status_text:
        menu_status_text.text = f'Connecting to {address}:{NETWORK_PORT}...'
    threading.Thread(
        target=_client_network_worker, args=(address, generation), daemon=True,
    ).start()


def _network_session_active(generation):
    return network_running.is_set() and generation == network_generation


def _host_network_worker(server, generation):
    global network_connection_socket
    while _network_session_active(generation):
        try:
            connection, address = server.accept()
        except socket.timeout:
            continue
        except OSError as error:
            if _network_session_active(generation):
                network_events.put(('error', str(error)))
            return
        if not _network_session_active(generation):
            connection.close()
            return
        network_connection_socket = connection
        network_events.put(('connected', address[0]))
        _network_exchange(connection, generation)


def _client_network_worker(address, generation):
    try:
        connection = socket.create_connection((address, NETWORK_PORT), timeout=5.0)
    except OSError as error:
        if _network_session_active(generation):
            network_events.put(('error', str(error)))
        return
    if not _network_session_active(generation):
        connection.close()
        return
    network_events.put(('connected', address))
    _network_exchange(connection, generation)


def _network_exchange(connection, generation):
    global network_connection_socket
    buffer = ''
    last_send = 0.0
    network_connection_socket = connection
    try:
        connection.settimeout(0.02)
        while _network_session_active(generation):
            now = system_time.monotonic()
            if now - last_send >= 0.05:
                with network_snapshot_lock:
                    snapshot = network_local_snapshot.copy()
                connection.sendall((json.dumps(snapshot) + '\n').encode('utf-8'))
                last_send = now
            try:
                chunk = connection.recv(4096)
            except socket.timeout:
                continue
            if not chunk:
                break
            buffer += chunk.decode('utf-8')
            while '\n' in buffer:
                line, buffer = buffer.split('\n', 1)
                packet = json.loads(line)
                required = ('x', 'y', 'z', 'yaw', 'attack_seq')
                if (
                    not isinstance(packet, dict)
                    or any(type(packet.get(key)) not in (int, float) for key in required[:4])
                    or type(packet.get('attack_seq')) is not int
                    or not all(math.isfinite(packet[key]) for key in required[:4])
                ):
                    if _network_session_active(generation):
                        network_events.put(('error', 'Received an invalid player update.'))
                    return
                if not _network_session_active(generation):
                    return
                network_events.put(('snapshot', packet))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        if _network_session_active(generation):
            network_events.put(('error', str(error)))
    finally:
        connection.close()
        if network_connection_socket is connection:
            network_connection_socket = None
        if _network_session_active(generation):
            network_events.put(('disconnected', 'The other player disconnected.'))


def process_network_events():
    global network_connected, network_remote_snapshot, network_status_label
    global remote_player, remote_attack_sequence, remote_ult_sequence
    global remote_cute_eyes_seq, player_charmed_timer, remote_hit_seq
    global remote_player_data, remote_player_char, remote_hp_bar_fill, remote_name_tag, remote_fear_label
    while True:
        try:
            event, payload = network_events.get_nowait()
        except queue.Empty:
            break
        if event == 'connected':
            network_connected = True
            if game_state == 'join_menu':
                begin_character_selection('multiplayer')
            elif game_state == 'selection':
                _update_selection_player2_slot()
            elif game_state == 'playing':
                _create_remote_player(network_remote_snapshot.get('char', 'puss') if network_remote_snapshot else 'puss')
            if menu_status_text:
                menu_status_text.text = f'Connected to {payload}.'
            if network_status_label:
                network_status_label.text = 'PLAYER CONNECTED'
        elif event == 'snapshot':
            network_remote_snapshot = payload
            if game_state == 'selection':
                _update_selection_player2_slot()
            if payload['attack_seq'] != remote_attack_sequence:
                remote_attack_sequence = payload['attack_seq']
                trigger_remote_player_attack(int(payload.get('attack_step', 0)))
                _check_remote_attack(payload)
            if payload.get('ult_seq', 0) != remote_ult_sequence and game_state == 'playing':
                remote_ult_sequence = payload.get('ult_seq', 0)
                if remote_ult_sequence > 0:
                    _spawn_remote_ring_of_fire(
                        float(payload.get('ult_cx', 0.0)),
                        float(payload.get('ult_cz', 0.0)),
                        float(payload.get('ult_yaw', 0.0)),
                    )
            if _ring_of_fire_active and not payload.get('ult_active', False) and remote_ult_sequence > 0:
                extinguish_ring_of_fire()
            if payload.get('cute_eyes_seq', 0) != remote_cute_eyes_seq and game_state == 'playing':
                remote_cute_eyes_seq = payload.get('cute_eyes_seq', 0)
                if remote_cute_eyes_seq > 0 and _entity_alive(player):
                    r_pos = Vec3(payload.get('x', 0.0), 0.0, payload.get('z', 0.0))
                    p_pos = Vec3(player.x, 0.0, player.z)
                    if (p_pos - r_pos).length() <= CUTE_EYES_RADIUS:
                        player_charmed_timer = CUTE_EYES_DURATION
                        safe_blink(player, color.rgb(255/255, 130/255, 210/255), duration=0.25)
                        _show_ability_banner('CHARMED BY CUTE EYES!', color.rgb(255/255, 160/255, 225/255))

            hit = payload.get('last_hit')
            if (
                isinstance(hit, dict)
                and hit.get('match_id') == match_id
                and hit.get('target_role') == network_role
            ):
                hit_id = hit.get('hit_id')
                hit_seq = int(hit.get('seq', 0))
                hit_ts = float(hit.get('ts', 0.0))
                fresh_hit = (system_time.monotonic() - hit_ts) <= 3.0 if hit_ts > 0 else True
                if (
                    hit_id
                    and hit_id not in applied_hit_ids
                    and hit_seq > remote_hit_seq
                    and fresh_hit
                    and game_state == 'playing'
                    and not is_paused
                ):
                    applied_hit_ids.add(hit_id)
                    if len(applied_hit_ids) > 512:
                        applied_hit_ids.clear()
                    remote_hit_seq = hit_seq
                    amt = clamp(float(hit.get('amount', 0.0)), 0.0, 50.0)
                    crit = bool(hit.get('crit', False))
                    apply_damage_to_player(amt)
                    if _entity_alive(player):
                        spawn_damage_number(player.position, amt, is_crit=crit)

            if (
                game_mode == 'multiplayer'
                and game_state == 'playing'
                and payload.get('match_id') == match_id
                and payload.get('state', 'playing') == 'playing'
                and payload.get('char') == remote_player_char
                and (payload.get('ko') or payload.get('hp', 100.0) <= 0)
            ):
                trigger_game_over(victory=True)
        elif event == 'disconnected':
            network_connected = False
            network_remote_snapshot = None
            if remote_player:
                deep_destroy(remote_player)
                remote_player = None
            remote_player_data = None
            remote_player_char = None
            remote_hp_bar_fill = None
            remote_name_tag = None
            if remote_fear_label:
                deep_destroy(remote_fear_label)
            remote_fear_label = None
            if game_state == 'selection':
                _update_selection_player2_slot()
            if menu_status_text:
                menu_status_text.text = payload
            if network_status_label:
                network_status_label.text = 'PLAYER DISCONNECTED'
        elif event == 'error':
            if menu_status_text:
                menu_status_text.text = f'Network error: {payload}'
            if network_status_label:
                network_status_label.text = f'NETWORK ERROR: {payload}'


def _create_remote_player(char_key='puss'):
    global remote_player, remote_player_data, remote_player_char
    global remote_player_walk_time, remote_hp_bar_fill, remote_name_tag
    global remote_fear_label

    if not network_connected or game_state != 'playing':
        return
    if _entity_alive(remote_player) and remote_player_char == char_key:
        return

    if remote_player:
        deep_destroy(remote_player)
        remote_player = None
        remote_player_data = None
        remote_hp_bar_fill = None
        remote_name_tag = None
        if remote_fear_label:
            deep_destroy(remote_fear_label)
        remote_fear_label = None

    builders = {'puss': build_puss, 'kitty': build_kitty, 'death': build_death, 'perrito': build_perrito}
    builder = builders.get(char_key, build_puss)
    data = builder(is_enemy=True) if char_key == 'puss' else builder()

    remote_player_data = data
    remote_player = data['root']
    remote_player_char = char_key
    remote_player_walk_time = 0.0
    remote_player.scale = Vec3(0.95, 0.95, 0.95) if char_key == 'perrito' else Vec3(1.0, 1.0, 1.0)

    char_display_names = {
        'puss': 'PUSS (P2)',
        'kitty': 'KITTY (P2)',
        'death': 'DEATH (P2)',
        'perrito': 'PERRITO (P2)',
    }
    y_bar = 2.8 if char_key == 'death' else (1.4 if char_key == 'perrito' else 2.3)
    hp_bg = Entity(parent=remote_player, model='cube', color=color.black,
                   scale=(1.2, 0.12, 0.04), position=(0, y_bar, 0), billboard=True)
    remote_hp_bar_fill = Entity(parent=hp_bg, model='cube', color=color.cyan,
                                scale=(0.96, 0.7, 1.0), position=(0, 0, -0.05))
    remote_name_tag = Text(
        parent=remote_player,
        text=char_display_names.get(char_key, 'PLAYER 2'),
        position=(0, y_bar + 0.22, 0),
        origin=(0, 0),
        scale=1.2,
        color=color.rgb(255/255, 215/255, 60/255),
        billboard=True,
    )

    if network_remote_snapshot:
        _apply_remote_snapshot(1.0)

    remote_fear_label = Text(
        parent=remote_player,
        text="FEAR!",
        position=(0, y_bar + 0.52, 0),
        origin=(0, 0),
        scale=1.5,
        color=color.rgb(210/255, 60/255, 255/255),
        billboard=True,
        visible=False,
    )


def _spawn_ground_sweep_vfx(pos, yaw):
    """Spawn a glowing crimson/magenta ground sweep slash ring at floor level."""
    sweep_ring = Entity(
        model='circle',
        color=color.rgba(255/255, 45/255, 110/255, 190/255),
        position=Vec3(pos.x, 0.06, pos.z),
        rotation=(90, yaw, 0),
        scale=(1.6, 1.6, 1.0),
        double_sided=True,
    )
    sweep_ring.animate_scale((9.2, 9.2, 1.0), duration=0.22, curve=curve.out_quad)
    sweep_ring.fade_out(duration=0.24)
    destroy(sweep_ring, delay=0.28)


def trigger_remote_player_attack(attack_step=0):
    """Animate attack combo stages on the remote player character."""
    if not _entity_alive(remote_player) or not remote_player_data:
        return
    remote_player._is_animating_attack = True
    arm_l = remote_player_data.get('left_arm')
    arm_r = remote_player_data.get('weapon_arm')

    if remote_player_char == 'death':
        if attack_step == 0:
            if arm_l:
                arm_l.animate_rotation(Vec3(-10, 0, 0), duration=0.09, curve=curve.linear)
                arm_l.animate_position(Vec3(-0.70, 1.82, 0.78), duration=0.09, curve=curve.linear)
            if arm_r:
                arm_r.animate_rotation(Vec3(-10, 0, 0), duration=0.09, curve=curve.linear)
                arm_r.animate_position(Vec3(0.70, 1.82, 0.78), duration=0.09, curve=curve.linear)
        elif attack_step == 1:
            if arm_l:
                arm_l.animate_rotation(Vec3(-35, 30, -20), duration=0.09, curve=curve.linear)
                arm_l.animate_position(Vec3(-0.70, 1.82, 0.45), duration=0.09, curve=curve.linear)
            if arm_r:
                arm_r.animate_rotation(Vec3(-35, -30, 20), duration=0.09, curve=curve.linear)
                arm_r.animate_position(Vec3(0.70, 1.82, 0.45), duration=0.09, curve=curve.linear)
        elif attack_step == 2:
            if arm_l:
                arm_l.animate_rotation(Vec3(-82, 10, -12), duration=0.09, curve=curve.linear)
                arm_l.animate_position(Vec3(-0.70, 2.02, 0.35), duration=0.09, curve=curve.linear)
            if arm_r:
                arm_r.animate_rotation(Vec3(-82, -10, 12), duration=0.09, curve=curve.linear)
                arm_r.animate_position(Vec3(0.70, 2.02, 0.35), duration=0.09, curve=curve.linear)
        else:
            if arm_l:
                arm_l.animate_rotation(Vec3(25, 75, -55), duration=0.10, curve=curve.linear)
                arm_l.animate_position(Vec3(-0.82, 1.18, 0.45), duration=0.10, curve=curve.linear)
            if arm_r:
                arm_r.animate_rotation(Vec3(25, -75, 55), duration=0.10, curve=curve.linear)
                arm_r.animate_position(Vec3(0.82, 1.18, 0.45), duration=0.10, curve=curve.linear)
            _spawn_ground_sweep_vfx(remote_player.position, remote_player.rotation_y)
    elif remote_player_char == 'perrito':
        if attack_step == 0:
            if arm_r: arm_r.animate_rotation(Vec3(-15, 0, 0), duration=0.07, curve=curve.linear)
            if arm_l: arm_l.animate_rotation(Vec3(-15, 0, 0), duration=0.07, curve=curve.linear)
        elif attack_step == 1:
            if arm_r: arm_r.animate_rotation(Vec3(0, -65, 15), duration=0.07, curve=curve.linear)
            if arm_l: arm_l.animate_rotation(Vec3(4, -45, 10), duration=0.07, curve=curve.linear)
        else:
            if arm_r: arm_r.animate_rotation(Vec3(-45, 20, -12), duration=0.07, curve=curve.linear)
            if arm_l: arm_l.animate_rotation(Vec3(-28, 15, -8), duration=0.07, curve=curve.linear)
    else:
        if arm_r:
            if attack_step == 0:
                arm_r.animate_rotation(Vec3(-5, 0, 0), duration=0.09, curve=curve.linear)
                arm_r.animate_position(Vec3(arm_r.x, arm_r.y, 0.65), duration=0.09, curve=curve.linear)
            elif attack_step == 1:
                arm_r.animate_rotation(Vec3(-20, -60, 35), duration=0.09, curve=curve.linear)
                arm_r.animate_position(Vec3(arm_r.x, arm_r.y, 0.30), duration=0.09, curve=curve.linear)
            else:
                arm_r.animate_rotation(Vec3(-85, 15, -15), duration=0.09, curve=curve.linear)
                arm_r.animate_position(Vec3(arm_r.x, arm_r.y + 0.22, 0.26), duration=0.09, curve=curve.linear)

    def _reset_remote_attack():
        if not _entity_alive(remote_player) or not remote_player_data:
            return
        al = remote_player_data.get('left_arm')
        ar = remote_player_data.get('weapon_arm')
        if remote_player_char == 'death':
            if al:
                al.animate_rotation(Vec3(0, 0, 0), duration=0.12, curve=curve.linear)
                al.animate_position(Vec3(-0.70, 1.82, 0.0), duration=0.12, curve=curve.linear)
            if ar:
                ar.animate_rotation(Vec3(0, 0, 0), duration=0.12, curve=curve.linear)
                ar.animate_position(Vec3(0.70, 1.82, 0.0), duration=0.12, curve=curve.linear)
        elif remote_player_char == 'perrito':
            if ar: ar.animate_rotation(Vec3(0, 0, 0), duration=0.10, curve=curve.linear)
            if al: al.animate_rotation(Vec3(0, 0, 0), duration=0.10, curve=curve.linear)
        else:
            if ar:
                ar.animate_rotation(Vec3(0, 0, 0), duration=0.12, curve=curve.linear)
                ar.animate_position(Vec3(ar.x, 1.0, 0.0), duration=0.12, curve=curve.linear)
        remote_player._is_animating_attack = False

    invoke(_reset_remote_attack, delay=0.18)


def _apply_remote_snapshot(dt):
    global remote_player, remote_player_data, remote_player_char
    global remote_player_walk_time, remote_hp_bar_fill
    global remote_invis_active, remote_gatita_active, remote_therapy_active, remote_therapy_ring

    if not _entity_alive(remote_player) or not network_remote_snapshot:
        return

    snapshot = network_remote_snapshot
    snap_char = snapshot.get('char')
    if snap_char in ('puss', 'kitty', 'death', 'perrito') and snap_char != remote_player_char:
        _create_remote_player(snap_char)
        return

    target = Vec3(snapshot['x'], snapshot['y'], snapshot['z'])
    dist_moved = (target - remote_player.position).length()
    remote_player.position = lerp(remote_player.position, target, min(1.0, dt * 14.0))
    angle_diff = (snapshot['yaw'] - remote_player.rotation_y + 180) % 360 - 180
    remote_player.rotation_y += angle_diff * min(1.0, 14.0 * dt)

    if _entity_alive(remote_hp_bar_fill) and 'hp' in snapshot:
        pct = clamp(snapshot['hp'] / 100.0, 0.0, 1.0)
        remote_hp_bar_fill.scale_x = max(0.01, pct * 0.96)
        remote_hp_bar_fill.x = -(1.0 - pct) * 0.48

    is_moving = snapshot.get('moving', dist_moved > 0.02)
    is_sprint = snapshot.get('sprinting', False)
    is_blocking = snapshot.get('blocking', False)

    if remote_player_data:
        leg_l = remote_player_data.get('leg_l')
        leg_r = remote_player_data.get('leg_r')
        leg_bl = remote_player_data.get('leg_bl')
        leg_br = remote_player_data.get('leg_br')
        tail = remote_player_data.get('tail')
        arm_l = remote_player_data.get('left_arm')
        arm_r = remote_player_data.get('weapon_arm')

        if is_moving:
            anim_speed = 22.0 if is_sprint else 13.0
            swing_amp = 36.0 if is_sprint else 22.0
            remote_player_walk_time += dt * anim_speed

            if remote_player_char == 'perrito':
                if leg_l: leg_l.rotation_x = math.sin(remote_player_walk_time) * swing_amp
                if leg_br: leg_br.rotation_x = math.sin(remote_player_walk_time) * swing_amp
                if leg_r: leg_r.rotation_x = -math.sin(remote_player_walk_time) * swing_amp
                if leg_bl: leg_bl.rotation_x = -math.sin(remote_player_walk_time) * swing_amp
                if tail: tail.rotation_y = math.sin(remote_player_walk_time * 2.2) * 35.0
            else:
                if leg_l: leg_l.rotation_x = math.sin(remote_player_walk_time) * swing_amp
                if leg_r: leg_r.rotation_x = -math.sin(remote_player_walk_time) * swing_amp
                if not getattr(remote_player, '_is_animating_attack', False) and not is_blocking:
                    if arm_l: arm_l.rotation_x = math.sin(remote_player_walk_time) * 14.0
                    if arm_r: arm_r.rotation_x = -math.sin(remote_player_walk_time) * 14.0
        else:
            if leg_l: leg_l.rotation_x = lerp(leg_l.rotation_x, 0, dt * 10)
            if leg_r: leg_r.rotation_x = lerp(leg_r.rotation_x, 0, dt * 10)
            if leg_bl: leg_bl.rotation_x = lerp(leg_bl.rotation_x, 0, dt * 10)
            if leg_br: leg_br.rotation_x = lerp(leg_br.rotation_x, 0, dt * 10)
            if not getattr(remote_player, '_is_animating_attack', False) and not is_blocking:
                if arm_l: arm_l.rotation = Vec3(0, 0, 0)
                if arm_r: arm_r.rotation = Vec3(0, 0, 0)

        if is_blocking:
            if remote_player_char == 'death':
                if arm_l: arm_l.rotation = Vec3(25, 45, -20)
                if arm_r: arm_r.rotation = Vec3(25, -45, 20)
            elif remote_player_char == 'perrito':
                if arm_r: arm_r.rotation = Vec3(10, -45, 30)
            else:
                if arm_r: arm_r.rotation = Vec3(25, -45, 20)

    snap_invis = bool(snapshot.get('invis', False))
    if snap_invis != remote_invis_active:
        remote_invis_active = snap_invis
        _set_entity_alpha(remote_player, 0.25 if snap_invis else 1.0)

    snap_gatita = bool(snapshot.get('gatita_active', False))
    if snap_gatita != remote_gatita_active:
        remote_gatita_active = snap_gatita
        r_weap = remote_player_data.get('weapon_entity') if remote_player_data else None
        if _entity_alive(r_weap):
            r_weap.color = color.rgb(255/255, 230/255, 120/255) if snap_gatita else color.rgb(225/255, 235/255, 245/255)

    snap_therapy = bool(snapshot.get('therapy_active', False))
    if snap_therapy != remote_therapy_active:
        remote_therapy_active = snap_therapy
        if snap_therapy:
            if remote_therapy_ring:
                deep_destroy(remote_therapy_ring)
            remote_therapy_ring = Entity(
                parent=remote_player,
                model='circle',
                color=color.rgba(255/255, 195/255, 120/255, 130/255),
                position=(0, 0.06, 0),
                rotation=(90, 0, 0),
                scale=(THERAPY_RADIUS * 2.0, THERAPY_RADIUS * 2.0, 1.0),
                double_sided=True,
            )
        elif remote_therapy_ring:
            deep_destroy(remote_therapy_ring)
            remote_therapy_ring = None


def _check_remote_attack(snapshot):
    if not _entity_alive(player) or game_state != 'playing' or is_paused:
        return
    remote_pos = Vec3(snapshot['x'], snapshot['y'], snapshot['z'])
    direction = Vec3(
        math.sin(math.radians(snapshot['yaw'])), 0,
        math.cos(math.radians(snapshot['yaw'])),
    )
    offset = player.position - remote_pos
    offset.y = 0
    r_char = snapshot.get('char', 'puss')
    r_step = int(snapshot.get('attack_step', 0))
    is_sweep = (r_char == 'death' and r_step == 3)
    hit_range = 4.2 if r_char == 'death' else (3.3 if r_char == 'perrito' else 2.8)
    if is_sweep:
        hit_range += 1.2
    elif r_step == 0:
        hit_range += 0.45
    if offset.length() <= hit_range:
        in_arc = is_sweep or offset.length() <= 0.01 or (direction.dot(offset.normalized()) > 0.15)
        if in_arc:
            base_dmg = (20.0 if is_sweep else 15.0) if r_char == 'death' else (7.0 if r_char == 'perrito' else 5.0)
            apply_damage_to_player(base_dmg)
            spawn_damage_number(player.position, base_dmg, is_crit=is_sweep)


# =============================================================================
# 3-PANEL CHARACTER SELECTION UI (Players | Selection | Preview)
# =============================================================================

card_buttons        = {}
player1_char_text   = None
player2_slot_refs   = None
preview_char_name   = None
preview_pivot       = None
preview_model       = None


def _update_selection_player2_slot():
    if not player2_slot_refs:
        return
    av_border, av_fill, av_num, n_text, c_text, s_text = player2_slot_refs
    names = {
        'puss':    'Puss in Boots',
        'kitty':   'Kitty Softpaws',
        'death':   'Death',
        'perrito': 'Perrito',
    }
    if network_connected:
        snap = network_remote_snapshot or {}
        char_key = snap.get('char')
        r_state = snap.get('state', 'selection')
        av_border.color = color.rgb(60/255, 160/255, 220/255)
        av_fill.color = color.rgb(45/255, 115/255, 180/255)
        av_num.color = color.white
        n_text.color = color.white
        c_text.text = names.get(char_key, 'Choosing...')
        c_text.color = color.rgb(255/255, 215/255, 0/255)
        s_text.text = '[ READY ]' if r_state == 'playing' else '[ CONNECTED ]'
        s_text.color = color.rgb(50/255, 230/255, 80/255)
    else:
        av_border.color = color.rgb(70/255, 70/255, 80/255)
        av_fill.color = color.rgb(50/255, 50/255, 60/255)
        av_num.color = color.gray
        n_text.color = color.gray
        c_text.text = '---'
        c_text.color = color.rgb(100/255, 100/255, 110/255)
        s_text.text = '[ Waiting... ]'
        s_text.color = color.rgb(140/255, 140/255, 150/255)


def setup_selection_menu():
    global player1_char_text, player2_slot_refs, preview_char_name, preview_pivot
    global game_state, menu_camera_pivot, preview_model

    for elem in list(selection_ui):
        deep_destroy(elem)
    selection_ui.clear()
    card_buttons.clear()
    if preview_model:
        deep_destroy(preview_model)
        preview_model = None
    if preview_pivot:
        deep_destroy(preview_pivot)
        preview_pivot = None

    game_state = 'selection'
    camera.parent = scene
    if menu_camera_pivot:
        deep_destroy(menu_camera_pivot)
        menu_camera_pivot = None
    camera.clip_plane_far = 75.0
    camera.fov = 50
    camera.position = (0, 1.2, -6.0)
    camera.rotation = (0, 0, 0)
    mouse.locked  = False
    mouse.visible = True

    preview_pivot = Entity(position=(1.28, 0.60, -2.0), scale=(0.58, 0.58, 0.58))
    Entity(parent=preview_pivot, model='cube', color=color.rgb(30/255, 30/255, 40/255),
           scale=(1.2, 0.10, 1.2), position=(0, -0.05, 0))
    Entity(parent=preview_pivot, model='cube', color=color.rgb(220/255, 50/255, 50/255),
           scale=(1.24, 0.03, 1.24), position=(0, 0.01, 0))

    top_title = Text(
        text   = "PUSS IN BOOTS : 3D BATTLE ARENA",
        origin = (0, 0),
        scale  = 1.8,
        y      = 0.45,
        z      = -0.05,
        color  = color.rgb(255/255, 200/255, 60/255),
    )
    selection_ui.append(top_title)

    def make_panel(bx, by, bw, bh, border_col, fill_col):
        border = Entity(parent=camera.ui, model='quad', color=border_col,
                        scale=(bw, bh), position=(bx, by), z=0.05)
        fill   = Entity(parent=camera.ui, model='quad',
                        color=color.rgb(fill_col[0]/255, fill_col[1]/255, fill_col[2]/255),
                        scale=(bw - 0.024, bh - 0.024), position=(bx, by), z=0.04)
        selection_ui.extend([border, fill])

    make_panel(-0.44, -0.02, 0.36, 0.78,
               color.rgb(220/255, 40/255, 40/255),
               (18, 16, 22))
    selection_ui.append(Text(
        text='PLAYERS', origin=(0, 0), scale=1.5,
        x=-0.44, y=0.32, z=-0.02, color=color.rgb(255/255, 80/255, 80/255),
    ))
    selection_ui.append(Entity(parent=camera.ui, model='quad',
                               color=color.rgb(220/255, 40/255, 40/255),
                               scale=(0.30, 0.005), position=(-0.44, 0.28), z=0.02))

    def make_player_slot(idx, name, char_name, status, status_col, y_top):
        av_border = Entity(parent=camera.ui, model='circle',
                           color=color.rgb(220/255, 40/255, 40/255) if idx == 0 else color.rgb(70/255, 70/255, 80/255),
                           scale=(0.060, 0.060), position=(-0.56, y_top + 0.005), z=0.02)
        av_fill = Entity(parent=camera.ui, model='circle',
                         color=color.rgb(255/255, 140/255, 40/255) if idx == 0 else color.rgb(50/255, 50/255, 60/255),
                         scale=(0.050, 0.050), position=(-0.56, y_top + 0.005), z=0.01)
        av_num = Text(text=str(idx+1), origin=(0, 0), scale=0.85,
                      x=-0.56, y=y_top + 0.005, z=-0.01,
                      color=color.white if idx == 0 else color.gray)
        n_text  = Text(text=name, origin=(-0.5, 0), scale=1.0,
                       x=-0.51, y=y_top + 0.015, z=-0.01,
                       color=color.white if idx == 0 else color.gray)
        c_text  = Text(text=char_name, origin=(-0.5, 0), scale=0.85,
                       x=-0.51, y=y_top - 0.022, z=-0.01,
                       color=color.rgb(255/255, 215/255, 0/255) if idx == 0 else color.rgb(100/255, 100/255, 110/255))
        s_text  = Text(text=status, origin=(-0.5, 0), scale=0.75,
                       x=-0.51, y=y_top - 0.052, z=-0.01,
                       color=status_col)
        selection_ui.extend([av_border, av_fill, av_num, n_text, c_text, s_text])
        return (av_border, av_fill, av_num, n_text, c_text, s_text)

    player1_char_text = make_player_slot(0, "Player 1 (Host)", "Puss in Boots",
                                         "[ READY ]",  color.rgb(50/255, 230/255, 80/255),  0.19)[4]
    player2_slot_refs = make_player_slot(1, "Player 2", "---", "[ Waiting... ]", color.rgb(140/255, 140/255, 150/255), 0.01)
    _update_selection_player2_slot()
    make_player_slot(2, "Player 3", "---", "[ Open Slot ]",  color.rgb(100/255, 100/255, 110/255), -0.15)
    make_player_slot(3, "Player 4", "---", "[ Open Slot ]",  color.rgb(100/255, 100/255, 110/255), -0.31)

    make_panel(0.0, -0.02, 0.44, 0.78,
               color.rgb(80/255, 80/255, 100/255),
               (14, 14, 18))
    selection_ui.append(Text(
        text='CHARACTER SELECTION', origin=(0, 0), scale=1.45,
        x=0.0, y=0.32, z=-0.02, color=color.white,
    ))
    selection_ui.append(Entity(parent=camera.ui, model='quad',
                               color=color.rgb(80/255, 80/255, 100/255),
                               scale=(0.40, 0.005), position=(0.0, 0.28), z=0.02))

    chars = [
        ('puss',    'Puss in Boots',  -0.095,  0.14, color.rgb(180/255, 90/255, 20/255),   color.rgb(255/255, 165/255, 50/255)),
        ('kitty',   'Kitty Softpaws',  0.095,  0.14, color.rgb(35/255, 45/255, 55/255),    color.rgb(80/255, 200/255, 220/255)),
        ('death',   'Death',          -0.095, -0.02, color.rgb(110/255, 18/255, 22/255),   color.rgb(220/255, 50/255, 60/255)),
        ('perrito', 'Perrito',         0.095, -0.02, color.rgb(35/255, 115/255, 125/255),  color.rgb(65/255, 215/255, 230/255)),
    ]

    for char_key, label_txt, x_pos, y_pos, btn_col, border_col in chars:
        card = Button(
            text            = label_txt,
            color           = btn_col,
            highlight_color = color.rgba(border_col[0], border_col[1], border_col[2], 0.7),
            text_color      = color.white,
            scale           = (0.165, 0.125),
            x               = x_pos,
            y               = y_pos,
            z               = 0.0,
            text_size       = 0.95,
        )
        card.on_click = lambda c=char_key: select_preview_character(c)
        selection_ui.append(card)
        card_buttons[char_key] = card

    btn_choose = Button(
        text            = "CHOOSE CHARACTER",
        color           = color.rgb(200/255, 30/255, 30/255),
        highlight_color = color.rgb(255/255, 80/255, 80/255),
        text_color      = color.white,
        scale           = (0.345, 0.074),
        position        = (0.0, -0.22),
        z               = 0.0,
        text_size       = 1.15,
    )
    btn_choose.on_click = confirm_and_start_game
    selection_ui.append(btn_choose)

    btn_back = Button(
        text='BACK', color=color.rgb(55/255, 55/255, 65/255),
        highlight_color=color.rgb(90/255, 90/255, 105/255),
        text_color=color.white, scale=(0.20, 0.06),
        position=(0.0, -0.34), text_size=0.9,
    )
    btn_back.on_click = return_from_character_selection
    selection_ui.append(btn_back)

    px, py, pw, ph = 0.44, -0.02, 0.36, 0.78
    half_w, half_h = pw / 2, ph / 2
    bthick = 0.018
    rc = color.rgb(220/255, 40/255, 40/255)

    selection_ui.extend([
        Entity(parent=camera.ui, model='quad', color=rc, scale=(pw + bthick, bthick), position=(px, py + half_h), z=0.01),
        Entity(parent=camera.ui, model='quad', color=rc, scale=(pw + bthick, bthick), position=(px, py - half_h), z=0.01),
        Entity(parent=camera.ui, model='quad', color=rc, scale=(bthick, ph), position=(px - half_w, py), z=0.01),
        Entity(parent=camera.ui, model='quad', color=rc, scale=(bthick, ph), position=(px + half_w, py), z=0.01),
    ])

    lbl_preview = Text(
        text='CHARACTER PREVIEW', origin=(0, 0), scale=1.4,
        x=px, y=0.32, z=-0.02, color=color.rgb(255/255, 80/255, 80/255),
    )
    preview_char_name = Text(
        text='Puss in Boots', origin=(0, 0), scale=1.4,
        x=px, y=-0.32, z=-0.02, color=color.orange,
    )
    selection_ui.extend([lbl_preview, preview_char_name])

    select_preview_character('puss')


def select_preview_character(char_key):
    """Switch the 3D rotating preview model and update selection indicators."""
    global preview_model, selected_preview_key
    selected_preview_key = char_key
    if preview_model:
        deep_destroy(preview_model)
        preview_model = None

    builders = {'puss': build_puss, 'kitty': build_kitty, 'death': build_death, 'perrito': build_perrito}
    result = builders[char_key]()
    preview_model = result['root']
    preview_model.parent = preview_pivot
    preview_model.position = Vec3(0, 0, 0)
    if char_key == 'death':
        preview_model.scale = Vec3(0.68, 0.68, 0.68)
    elif char_key == 'perrito':
        preview_model.scale = Vec3(0.85, 0.85, 0.85)
    else:
        preview_model.scale = Vec3(0.72, 0.72, 0.72)

    names = {'puss': 'Puss in Boots', 'kitty': 'Kitty Softpaws', 'death': 'Death', 'perrito': 'Perrito'}
    name_cols = {
        'puss': color.orange,
        'kitty': color.cyan,
        'death': color.rgb(255/255, 80/255, 80/255),
        'perrito': color.rgb(65/255, 215/255, 230/255),
    }
    if preview_char_name:
        preview_char_name.text  = names[char_key]
        preview_char_name.color = name_cols[char_key]
    if player1_char_text:
        player1_char_text.text  = names[char_key]
    for k, btn_ent in card_buttons.items():
        btn_ent.scale = (0.175, 0.133) if k == char_key else (0.165, 0.125)


def confirm_and_start_game():
    start_game(selected_preview_key)


def return_from_character_selection():
    global preview_model, preview_pivot
    for elem in selection_ui:
        deep_destroy(elem)
    selection_ui.clear()
    if preview_model:
        deep_destroy(preview_model)
        preview_model = None
    if preview_pivot:
        deep_destroy(preview_pivot)
        preview_pivot = None
    if game_mode == 'multiplayer':
        stop_network_session()
        show_multiplayer_menu()
    else:
        show_singleplayer_menu()


# =============================================================================
# GAME START & MATCH STATE RESET
# =============================================================================

CAMERA_CONFIG = {
    'puss':    {'pivot_height': 1.05, 'cam_pos': Vec3(0, 0.35, -4.5), 'cam_rot': Vec3(4, 0, 0), 'fov': 50},
    'kitty':   {'pivot_height': 0.90, 'cam_pos': Vec3(0, 0.30, -4.2), 'cam_rot': Vec3(3, 0, 0), 'fov': 50},
    'death':   {'pivot_height': 2.10, 'cam_pos': Vec3(0, 1.00, -8.2), 'cam_rot': Vec3(5, 0, 0), 'fov': 55},
    'perrito': {'pivot_height': 0.65, 'cam_pos': Vec3(0, 0.40, -3.8), 'cam_rot': Vec3(6, 0, 0), 'fov': 52},
}
current_pivot_height = 1.05

cam_base_pos   = Vec3(0, 0.35, -4.5)
cam_base_z     = -4.5
cam_base_fov   = 50.0
cam_zoom_delta = 0.0
cam_fov_delta  = 0.0
cam_shake_time = 0.0
cam_shake_duration = 0.0
cam_shake_intensity = 0.0

cute_eyes_cooldown = 0.0
CUTE_EYES_COOLDOWN = 12.0
CUTE_EYES_RADIUS   = 10.0
CUTE_EYES_DURATION = 3.0

gatita_cooldown    = 0.0
GATITA_COOLDOWN    = 28.0
gatita_remaining   = 0.0
GATITA_DURATION    = 10.0

shadow_cooldown    = 0.0
SHADOW_COOLDOWN    = 25.0
shadow_remaining   = 0.0
SHADOW_DURATION    = 3.0

therapy_cooldown   = 0.0
THERAPY_COOLDOWN   = 22.0
therapy_remaining  = 0.0
THERAPY_DURATION   = 6.0
THERAPY_RADIUS     = 7.0
THERAPY_HEAL_RATE  = 6.0
therapy_aura_ring  = None

dummy_damage_total = 0.0
dummy_dps_window_start = 0.0
dummy_last_hit_time = 0.0
hud_dps_text       = None

combo_step         = 0
combo_count        = 0
combo_reset_timer  = 0.0
COMBO_WINDOW       = 2.0
block_start_time   = 0.0
next_hit_guaranteed_crit = False
arena_obstacles    = []


def reset_match_state():
    """Single source of truth for resetting per-match timers, abilities, and combat state."""
    global match_id, kills_count, player_hp, camera_yaw, camera_pitch
    global easter_egg_progress, easter_egg_active, easter_egg_escape_used, easter_egg_mouse_unlocked
    global cam_zoom_delta, cam_fov_delta, cam_shake_time, cam_shake_duration, cam_shake_intensity
    global dash_cooldown, _whistle_cooldown, _whistle_remaining, _ult_cooldown, _ult_audio_remaining
    global nine_lives_active, nine_lives_used, nine_lives_count, nine_lives_immunity, nine_lives_blink_timer
    global cute_eyes_cooldown, gatita_cooldown, gatita_remaining, shadow_cooldown, shadow_remaining
    global therapy_cooldown, therapy_remaining, therapy_aura_ring
    global dummy_damage_total, dummy_dps_window_start, dummy_last_hit_time
    global player_charmed_timer, network_cute_eyes_seq, remote_cute_eyes_seq
    global remote_invis_active, remote_gatita_active, remote_therapy_active, remote_therapy_ring
    global combo_step, combo_count, combo_reset_timer, block_start_time, next_hit_guaranteed_crit
    global network_hit_seq, remote_hit_seq, network_last_hit, applied_hit_ids

    match_id = uuid.uuid4().hex[:12]
    kills_count = 0
    player_hp = player_max_hp
    camera_yaw = 0.0
    camera_pitch = 3.0
    easter_egg_progress = 0
    easter_egg_active = False
    easter_egg_escape_used = False
    easter_egg_mouse_unlocked = False

    cam_zoom_delta = 0.0
    cam_fov_delta = 0.0
    cam_shake_time = 0.0
    cam_shake_duration = 0.0
    cam_shake_intensity = 0.0

    dash_cooldown = 0.0
    _whistle_cooldown = 0.0
    _whistle_remaining = 0.0
    _ult_cooldown = 0.0
    _ult_audio_remaining = 0.0

    nine_lives_active = False
    nine_lives_used = False
    nine_lives_count = 0
    nine_lives_immunity = 0.0
    nine_lives_blink_timer = 0.0

    cute_eyes_cooldown = 0.0
    gatita_cooldown = 0.0
    gatita_remaining = 0.0
    shadow_cooldown = 0.0
    shadow_remaining = 0.0
    therapy_cooldown = 0.0
    therapy_remaining = 0.0
    if therapy_aura_ring:
        deep_destroy(therapy_aura_ring)
        therapy_aura_ring = None

    dummy_damage_total = 0.0
    dummy_dps_window_start = 0.0
    dummy_last_hit_time = 0.0

    player_charmed_timer = 0.0
    network_cute_eyes_seq = 0
    remote_cute_eyes_seq = 0
    network_hit_seq = 0
    remote_hit_seq = 0
    network_last_hit = None
    applied_hit_ids.clear()
    remote_invis_active = False
    remote_gatita_active = False
    remote_therapy_active = False
    if remote_therapy_ring:
        deep_destroy(remote_therapy_ring)
        remote_therapy_ring = None

    combo_step = 0
    combo_count = 0
    combo_reset_timer = 0.0
    block_start_time = 0.0
    next_hit_guaranteed_crit = False

    for obs in list(arena_obstacles):
        deep_destroy(obs.get('entity'))
    arena_obstacles.clear()


def trigger_camera_shake(intensity=0.14, duration=0.16):
    global cam_shake_intensity, cam_shake_duration, cam_shake_time
    cam_shake_intensity = max(cam_shake_intensity, intensity)
    cam_shake_duration = max(0.01, duration)
    cam_shake_time = duration


def spawn_arena_cover():
    """Place low-poly stone pillars and wooden crates around the arena for cover."""
    for obs in list(arena_obstacles):
        deep_destroy(obs.get('entity'))
    arena_obstacles.clear()

    cover_specs = [
        (-13.0, -13.0, 1.4, 4.0, 'pillar'),
        (13.0, -13.0, 1.4, 4.0, 'pillar'),
        (-13.0, 13.0, 1.4, 4.0, 'pillar'),
        (13.0, 13.0, 1.4, 4.0, 'pillar'),
        (-18.0, 0.0, 1.2, 1.8, 'crate'),
        (18.0, 0.0, 1.2, 1.8, 'crate'),
    ]
    for cx, cz, rad, height, kind in cover_specs:
        if kind == 'pillar':
            ent = Entity(
                model='cube',
                color=color.rgb(110/255, 115/255, 125/255),
                texture='white_cube',
                scale=(rad * 1.7, height, rad * 1.7),
                position=(cx, height * 0.5, cz),
            )
            Entity(parent=ent, model='cube', color=color.rgb(85/255, 90/255, 100/255),
                   scale=(1.15, 0.12, 1.15), position=(0, 0.5, 0))
        else:
            ent = Entity(
                model='cube',
                color=color.rgb(135/255, 88/255, 45/255),
                texture='white_cube',
                scale=(rad * 1.8, height, rad * 1.8),
                position=(cx, height * 0.5, cz),
            )
        arena_obstacles.append({'entity': ent, 'x': cx, 'z': cz, 'radius': rad})


def start_game(char_key):
    global player, weapon_arm, arm_left, leg_left, leg_right, body_entity, weapon_entity
    global leg_back_l, leg_back_r, tail_entity
    global game_state, selected_char, camera_pivot, current_pivot_height
    global BASE_SPEED, player_damage, active_bots
    global preview_pivot, preview_model
    global training_dummy, network_status_label, match_cheats
    global cam_base_pos, cam_base_z, cam_base_fov

    reset_match_state()

    selected_char = char_key
    match_cheats = pending_cheats.copy()
    pending_cheats.clear()
    camera.clip_plane_far = 75.0
    cam_cfg = CAMERA_CONFIG.get(char_key, CAMERA_CONFIG['puss'])
    current_pivot_height = cam_cfg['pivot_height']

    if selected_char == 'death':
        BASE_SPEED    = 12.0
        player_damage = 15.0
    elif selected_char == 'perrito':
        BASE_SPEED    = 9.5
        player_damage = 7.0
    else:
        BASE_SPEED    = 7.0
        player_damage = 5.0

    for elem in selection_ui:
        deep_destroy(elem)
    selection_ui.clear()

    if preview_model:
        deep_destroy(preview_model)
        preview_model = None
    if preview_pivot:
        deep_destroy(preview_pivot)
        preview_pivot = None

    builders = {'puss': build_puss, 'kitty': build_kitty, 'death': build_death, 'perrito': build_perrito}
    result    = builders[char_key]()

    player        = result['root']
    weapon_arm    = result['weapon_arm']
    arm_left      = result['left_arm']
    leg_left      = result['leg_l']
    leg_right     = result['leg_r']
    leg_back_l    = result.get('leg_bl', None)
    leg_back_r    = result.get('leg_br', None)
    tail_entity   = result.get('tail', None)
    body_entity   = result['body']
    weapon_entity = result['weapon']

    if game_mode == 'training':
        player.position = Vec3(0, 0, -8)
    elif game_mode == 'multiplayer':
        player.position = Vec3(0, 0, -6 if network_role == 'host' else 6)
        player.rotation_y = 0 if network_role == 'host' else 180
    else:
        player.position = Vec3(0, 0, 0)

    camera_pivot = Entity(position=player.position + Vec3(0, current_pivot_height, 0))
    camera.parent   = camera_pivot
    camera.position = cam_cfg['cam_pos']
    camera.rotation = cam_cfg['cam_rot']
    camera.fov      = cam_cfg.get('fov', 50)
    cam_base_pos    = Vec3(cam_cfg['cam_pos'])
    cam_base_z      = cam_cfg['cam_pos'].z
    cam_base_fov    = float(cam_cfg.get('fov', 50))

    teardown_ring_of_fire()
    spawn_arena_cover()

    mouse.locked = True
    game_state = 'playing'

    for bot in active_bots:
        deep_destroy(bot.root)
    active_bots.clear()

    training_dummy = None
    if game_mode == 'pve':
        for _ in range(MAX_BOTS):
            spawn_bot()
    elif game_mode == 'training':
        training_dummy = PussBot(Vec3(0, 0, 0), training_dummy=True)
        active_bots.append(training_dummy)

    build_hud()
    if game_mode == 'training':
        network_status_label = Text(
            parent=camera.ui, text='TRAINING DUMMY: IMMORTAL',
            origin=(0, 0), scale=1.0, position=(0, 0.43),
            color=color.rgb(255/255, 220/255, 90/255),
        )
    elif game_mode == 'multiplayer':
        network_status_label = Text(
            parent=camera.ui,
            text='PLAYER CONNECTED' if network_connected else 'WAITING FOR PLAYER',
            origin=(0, 0), scale=0.85, position=(0, 0.43),
            color=color.rgb(130/255, 230/255, 150/255),
        )
        if network_connected:
            _create_remote_player(network_remote_snapshot.get('char', 'puss') if network_remote_snapshot else 'puss')


# =============================================================================
# HUD & COMBAT UI
# =============================================================================
hud_char_name       = None
hud_hp_bar_bg       = None
hud_hp_bar_fill     = None
hud_hp_text         = None
hud_dash_text       = None
hud_kills_text      = None
hud_special_perk    = None
hud_controls        = None
hud_whistle_icon    = None
hud_whistle_cooldown = None
WHISTLE_ICON_SIZE   = 0.15
hud_ult_icon        = None
hud_ult_cooldown    = None
ULT_ICON_SIZE       = 0.16
hud_ability_icon    = None
hud_ability_cooldown = None
ABILITY_ICON_SIZE   = 0.15
hud_combo_text      = None
HUD_FONT = next(
    (font_name for font_name in ('GoogleSansPro-Regular.ttf', 'GoogleSans-Regular.ttf')
     if (current_dir / font_name).is_file()),
    'OpenSans-Regular.ttf',
)
block_indicator     = None
autoblock_banner    = None
nine_lives_active   = False
nine_lives_used     = False
nine_lives_count    = 0
nine_lives_immunity = 0.0
nine_lives_blink_timer = 0.0
hud_nine_lives_ui   = []
hud_nine_lives_icon = None
hud_nine_lives_icons = []
hud_nine_lives_scratches = []
hud_nine_lives_hint = None


def build_hud():
    global hud_char_name, hud_hp_bar_bg, hud_hp_bar_fill, hud_hp_text, hud_dash_text
    global hud_kills_text, hud_controls, block_indicator
    global hud_whistle_icon, hud_whistle_cooldown, hud_ult_icon, hud_ult_cooldown
    global hud_ability_icon, hud_ability_cooldown, hud_combo_text, hud_dps_text

    names = {
        'puss':    'Puss in Boots',
        'kitty':   'Kitty Softpaws',
        'death':   'Death (The Wolf)',
        'perrito': 'Perrito (The Therapy Dog)',
    }

    hud_char_name = Text(
        text   = f"Hero: {names[selected_char]}",
        origin = (-0.5, 0.5),
        scale  = 1.15,
        x      = -0.85,
        y      = 0.47,
        color  = color.rgb(255/255, 215/255, 0/255),
    )
    hud_hp_bar_bg = Entity(
        parent = camera.ui, model = 'quad', color = color.rgb(40/255, 20/255, 20/255),
        scale = (0.32, 0.038), origin = (-0.5, 0.5), x = -0.85, y = 0.42,
    )
    hud_hp_bar_fill = Entity(
        parent = camera.ui, model = 'quad', color = color.rgb(50/255, 220/255, 70/255),
        scale = (0.316, 0.034), origin = (-0.5, 0.5), x = -0.848, y = 0.418,
    )
    hud_hp_text = Text(
        text = "HP: 100 / 100 (100%)", origin = (-0.5, 0.5), scale = 0.95,
        x = -0.51, y = 0.418, color = color.white,
    )
    hud_dash_text = Text(
        text = f"DASH [{_format_control_binding(controls['dash'])}]: Ready",
        origin = (-0.5, 0.5), scale = 1.05, x = -0.85, y = 0.36, color = color.cyan,
    )
    hud_kills_text = Text(
        text = "BOTS DEFEATED: 0", origin = (0.5, 0.5), scale = 1.2,
        x = 0.85, y = 0.47, color = color.rgb(255/255, 140/255, 40/255),
    )

    hud_controls = Text(
        text   = (
            f"{_format_control_binding(controls['forward'])}/"
            f"{_format_control_binding(controls['backward'])}/"
            f"{_format_control_binding(controls['left'])}/"
            f"{_format_control_binding(controls['right'])}: Move | "
            f"{_format_control_binding(controls['jump'])}: Jump | "
            f"{_format_control_binding(controls['sprint'])}: Sprint | "
            f"{_format_control_binding(controls['dash'])}: Dash | "
            f"{_format_control_binding(controls['block'])}: Block | "
            f"{_format_control_binding(controls['attack'])}: Attack | "
            f"Scroll: Zoom/FOV"
            + (
                f" | {_format_control_binding(controls['ability'])}: Whistle"
                f" | {_format_control_binding(controls.get('ult', 'x'))}: Ring of Fire"
                if selected_char == 'death' else (
                    f" | {_format_control_binding(controls['ability'])}: Cute Eyes"
                    f" | {_format_control_binding(controls.get('ability2', 'q'))}: 9 Lives"
                    f" | {_format_control_binding(controls.get('ult', 'x'))}: Gatita Blade"
                    if selected_char == 'puss' else (
                        f" | {_format_control_binding(controls.get('ability2', 'q'))}: 9 Lives"
                        f" | {_format_control_binding(controls.get('ult', 'x'))}: Shadow Step"
                        if selected_char == 'kitty' else (
                            f" | {_format_control_binding(controls['ability'])}: Cute Eyes"
                            f" | {_format_control_binding(controls.get('ult', 'x'))}: Therapy Aura"
                            if selected_char == 'perrito' else ''
                        )
                    )
                )
            )
        ),
        origin = (0, -0.5), scale = 0.85, y = -0.47,
        color = color.rgb(200/255, 200/255, 200/255), font = HUD_FONT,
    )

    if selected_char == 'death':
        icon_x, icon_y = 0.63, -0.36
        hud_whistle_icon = Entity(
            parent = camera.ui, model = 'quad', texture = _safe_tex('whistle.png'),
            color = color.white, scale = (WHISTLE_ICON_SIZE, WHISTLE_ICON_SIZE),
            position = (icon_x, icon_y), z = 0,
        )
        hud_whistle_cooldown = Entity(
            parent = camera.ui, model = 'quad', color = color.black,
            scale = (WHISTLE_ICON_SIZE, 0.001), origin = (0, 0.5),
            position = (icon_x, icon_y + WHISTLE_ICON_SIZE / 2), z = -0.01, visible = False,
        )
        update_whistle_hud()

        ult_x, ult_y = 0.80, -0.36
        hud_ult_icon = Entity(
            parent = camera.ui, model = 'quad', texture = _safe_tex('ringfire.png'),
            color = color.white, scale = (ULT_ICON_SIZE, ULT_ICON_SIZE),
            position = (ult_x, ult_y), z = 0,
        )
        hud_ult_cooldown = Entity(
            parent = camera.ui, model = 'quad', color = color.black,
            scale = (ULT_ICON_SIZE, 0.001), origin = (0, 0.5),
            position = (ult_x, ult_y + ULT_ICON_SIZE / 2), z = -0.01, visible = False,
        )
        update_ult_hud()

    if selected_char in ('puss', 'kitty'):
        _build_nine_lives_hud()

    if selected_char in ('puss', 'kitty', 'perrito'):
        ab_x, ab_y = 0.63, -0.36
        hud_ability_icon = Entity(
            parent = camera.ui, model = 'quad', texture = _safe_tex('assets/cuteeyes.png'),
            color = color.white, scale = (ABILITY_ICON_SIZE, ABILITY_ICON_SIZE),
            position = (ab_x, ab_y), z = 0,
        )
        hud_ability_cooldown = Entity(
            parent = camera.ui, model = 'quad', color = color.black,
            scale = (ABILITY_ICON_SIZE, 0.001), origin = (0, 0.5),
            position = (ab_x, ab_y + ABILITY_ICON_SIZE / 2), z = -0.01, visible = False,
        )

    block_indicator = Text(
        text="BLOCKING", origin=(0, 0), position=(0, -0.28),
        scale=1.25, color=color.azure, font=HUD_FONT, visible=False,
    )
    hud_combo_text = Text(
        text="", origin=(0.5, 0.5), position=(0.85, 0.39),
        scale=1.9, color=color.rgb(255/255, 200/255, 40/255), font=HUD_FONT, visible=False,
    )
    if game_mode == 'training':
        hud_dps_text = Text(
            text="DPS: 0.0 | TOTAL: 0", origin=(-0.5, 0.5), position=(-0.85, 0.30),
            scale=0.95, color=color.rgb(120/255, 235/255, 180/255), font=HUD_FONT,
        )


def update_combo_hud():
    if not hud_combo_text:
        return
    if combo_count >= 2:
        hud_combo_text.text = f"x{combo_count}"
        if combo_count >= 10:
            hud_combo_text.color = color.rgb(255/255, 75/255, 45/255)
        elif combo_count >= 5:
            hud_combo_text.color = color.rgb(255/255, 145/255, 30/255)
        else:
            hud_combo_text.color = color.rgb(255/255, 215/255, 50/255)
        hud_combo_text.visible = True
        hud_combo_text.scale = 2.35
        hud_combo_text.animate_scale(1.9, duration=0.14, curve=curve.out_quad)
    else:
        hud_combo_text.visible = False


def _build_nine_lives_hud():
    global hud_nine_lives_icon, hud_nine_lives_hint
    for elem in list(hud_nine_lives_ui):
        deep_destroy(elem)
    hud_nine_lives_ui.clear()
    hud_nine_lives_icons.clear()
    hud_nine_lives_scratches.clear()

    nl_x, nl_y = 0.80, -0.36
    hud_nine_lives_icon = Entity(
        parent = camera.ui, model = 'quad', texture = _safe_tex('assets/9lives.png'),
        color = color.white, scale = (ABILITY_ICON_SIZE, ABILITY_ICON_SIZE),
        position = (nl_x, nl_y), z = 0,
    )
    hud_nine_lives_hint = Text(
        parent = camera.ui, text = _format_control_binding(controls.get('ability2', 'q')),
        origin = (0, 0), position = (nl_x, nl_y - ABILITY_ICON_SIZE / 2 + 0.012),
        scale = 1.1, color = color.rgb(150/255, 80/255, 30/255), font = HUD_FONT, z = -0.02,
    )
    hud_nine_lives_ui.extend([hud_nine_lives_icon, hud_nine_lives_hint])
    update_nine_lives_hud()


def update_nine_lives_hud(life_lost=False, dead=False):
    if not hud_nine_lives_icon:
        return
    if not nine_lives_used:
        hud_nine_lives_icon.color = color.white
        if hud_nine_lives_hint:
            hud_nine_lives_hint.visible = True
    elif dead or nine_lives_count <= 0:
        hud_nine_lives_icon.color = color.rgb(90/255, 90/255, 95/255)
        if hud_nine_lives_hint:
            hud_nine_lives_hint.visible = False
    else:
        hud_nine_lives_icon.color = color.rgba(255/255, 255/255, 255/255, 190/255)
        if hud_nine_lives_hint:
            hud_nine_lives_hint.visible = True


def activate_nine_lives():
    global nine_lives_active, nine_lives_used, nine_lives_count
    if selected_char not in ('puss', 'kitty') or nine_lives_used or game_state != 'playing':
        return
    nine_lives_used = True
    nine_lives_active = True
    nine_lives_count = 9
    update_nine_lives_hud()
    _show_ability_banner('9 LIVES ACTIVATED!', color.white)


def _show_ability_banner(text_str, text_color=color.white):
    banner = Text(
        text=text_str, origin=(0, 0), position=(0, 0.28),
        scale=1.7, color=text_color, font=HUD_FONT, parent=camera.ui,
    )
    banner.fade_out(duration=0.5, delay=1.2)
    destroy(banner, delay=1.8)


def cast_cute_eyes():
    global cute_eyes_cooldown, network_cute_eyes_seq
    if selected_char not in ('puss', 'perrito') or cute_eyes_cooldown > 0 or game_state != 'playing' or not _entity_alive(player):
        return
    cute_eyes_cooldown = CUTE_EYES_COOLDOWN
    network_cute_eyes_seq += 1
    update_ability_hud()
    for bot in list(active_bots):
        if _bot_alive(bot) and (bot.root.position - player.position).length() <= CUTE_EYES_RADIUS:
            bot.stun_timer = max(bot.stun_timer, CUTE_EYES_DURATION)
            safe_blink(bot.root, color.rgb(255/255, 130/255, 210/255), duration=0.25)
    _show_ability_banner('CUTE EYES!', color.rgb(255/255, 160/255, 225/255))


def cast_gatita_blade():
    global gatita_cooldown, gatita_remaining
    if selected_char != 'puss' or gatita_cooldown > 0 or gatita_remaining > 0 or game_state != 'playing' or not _entity_alive(player):
        return
    gatita_cooldown = GATITA_COOLDOWN
    gatita_remaining = GATITA_DURATION
    if _entity_alive(weapon_entity):
        weapon_entity.color = color.rgb(255/255, 230/255, 120/255)
    trigger_camera_shake(0.14, 0.16)
    _show_ability_banner('GATITA BLADE! (75% AUTO-BLOCK)', color.rgb(255/255, 225/255, 110/255))


def _set_entity_alpha(ent, alpha_val):
    if not _entity_alive(ent):
        return
    for child in ent.children:
        if isinstance(child, Text) or not _entity_alive(child):
            continue
        if hasattr(child, 'color') and hasattr(child, 'model') and child.model:
            try:
                c = child.color
                child.color = color.rgba(c[0], c[1], c[2], alpha_val)
            except Exception:
                pass
        _set_entity_alpha(child, alpha_val)


def cast_shadow_step():
    global shadow_cooldown, shadow_remaining
    if selected_char != 'kitty' or shadow_cooldown > 0 or shadow_remaining > 0 or game_state != 'playing' or not _entity_alive(player):
        return
    shadow_cooldown = SHADOW_COOLDOWN
    shadow_remaining = SHADOW_DURATION
    _set_entity_alpha(player, 0.35)
    trigger_camera_shake(0.14, 0.16)
    _show_ability_banner('SHADOW STEP!', color.rgb(110/255, 220/255, 245/255))


def cast_therapy_aura():
    global therapy_cooldown, therapy_remaining, therapy_aura_ring
    if selected_char != 'perrito' or therapy_cooldown > 0 or therapy_remaining > 0 or game_state != 'playing' or not _entity_alive(player):
        return
    therapy_cooldown = THERAPY_COOLDOWN
    therapy_remaining = THERAPY_DURATION
    if therapy_aura_ring:
        deep_destroy(therapy_aura_ring)
    therapy_aura_ring = Entity(
        parent=player, model='circle', color=color.rgba(255/255, 195/255, 120/255, 130/255),
        position=(0, 0.06, 0), rotation=(90, 0, 0),
        scale=(THERAPY_RADIUS * 2.0, THERAPY_RADIUS * 2.0, 1.0), double_sided=True,
    )
    trigger_camera_shake(0.10, 0.14)
    _show_ability_banner('THERAPY AURA! (HEAL + SLOW)', color.rgb(255/255, 200/255, 140/255))


def record_dummy_damage(amount):
    global dummy_damage_total, dummy_dps_window_start, dummy_last_hit_time
    now = system_time.monotonic()
    if dummy_last_hit_time == 0.0 or (now - dummy_last_hit_time) > 3.0:
        dummy_damage_total = 0.0
        dummy_dps_window_start = now
    dummy_damage_total += amount
    dummy_last_hit_time = now
    elapsed = max(0.5, now - dummy_dps_window_start)
    if hud_dps_text:
        hud_dps_text.text = f"DPS: {dummy_damage_total / elapsed:.1f} | TOTAL: {int(dummy_damage_total)}"


def activate_easter_egg():
    global easter_egg_active, easter_egg_map_ui
    global easter_egg_player_marker, easter_egg_bot_markers, easter_egg_cursor

    easter_egg_active = True
    radar_border = Entity(parent=camera.ui, model='quad', color=color.rgb(35/255, 190/255, 210/255),
                          scale=(0.35, 0.35), position=(-0.78, 0.69, 0.03))
    radar_panel = Entity(parent=camera.ui, model='quad', color=color.rgba(8/255, 15/255, 24/255, 225/255),
                         scale=(0.34, 0.34), position=(-0.78, 0.69, 0.02))
    arena_field = Entity(parent=camera.ui, model='quad', color=color.rgba(25/255, 55/255, 58/255, 220/255),
                         scale=(0.27, 0.20), position=(-0.78, 0.675, 0.01))
    radar_title = Text(parent=camera.ui, text='NUKEYES // RADAR', origin=(0, 0), scale=0.72,
                       color=color.cyan, position=(-0.78, 0.815, -0.03))
    horizontal_grid = Entity(parent=camera.ui, model='quad', color=color.rgba(110/255, 160/255, 160/255, 100/255),
                             scale=(0.25, 0.002), position=(-0.78, 0.675, 0))
    vertical_grid = Entity(parent=camera.ui, model='quad', color=color.rgba(110/255, 160/255, 160/255, 100/255),
                           scale=(0.002, 0.18), position=(-0.78, 0.675, 0))
    mode_banner = Entity(parent=camera.ui, model='quad', color=color.rgba(8/255, 15/255, 24/255, 230/255),
                       scale=(0.62, 0.13), position=(0, 0.85, 0.03))
    mode_title = Text(parent=camera.ui, text='NUKE MODE ACTIVATED', origin=(0, 0), scale=1.25,
                      color=color.lime, position=(0, 0.87, -0.03))
    mode_instructions = Text(parent=camera.ui, text='ESC: UNLOCK MOUSE  |  CLICK: DETONATE', origin=(0, 0),
                             scale=0.72, color=color.white, position=(0, 0.81, -0.03))
    easter_egg_map_ui = [
        radar_border, radar_panel, arena_field, radar_title,
        horizontal_grid, vertical_grid, mode_banner, mode_title, mode_instructions,
    ]
    easter_egg_player_marker = Entity(parent=camera.ui, model='circle', color=color.lime, scale=(0.022, 0.022), z=-0.02)
    easter_egg_map_ui.append(easter_egg_player_marker)
    easter_egg_bot_markers = []
    for _ in range(MAX_BOTS):
        marker = Entity(parent=camera.ui, model='circle', color=color.rgb(255/255, 75/255, 55/255),
                        scale=(0.016, 0.016), visible=False, z=-0.02)
        easter_egg_bot_markers.append(marker)
        easter_egg_map_ui.append(marker)
    easter_egg_cursor = Entity(parent=camera.ui, model='circle', color=color.rgba(255/255, 75/255, 35/255, 90/255),
                               scale=(0.22, 0.22), position=(0, 0, -0.08), visible=False)
    update_easter_egg_map()


def update_easter_egg_map():
    if not easter_egg_active or not easter_egg_player_marker or not _entity_alive(player):
        return
    map_x, map_y = -0.78, 0.675
    easter_egg_player_marker.position = (
        map_x + clamp(player.x / PLATFORM_HALF, -1, 1) * 0.12,
        map_y + clamp(player.z / PLATFORM_HALF, -1, 1) * 0.085,
        0.01,
    )
    living_bots = [bot for bot in active_bots if _bot_alive(bot)]
    for marker, bot in zip(easter_egg_bot_markers, living_bots):
        marker.position = (
            map_x + clamp(bot.root.x / PLATFORM_HALF, -1, 1) * 0.12,
            map_y + clamp(bot.root.z / PLATFORM_HALF, -1, 1) * 0.085,
            0.01,
        )
        marker.visible = True
    for marker in easter_egg_bot_markers[len(living_bots):]:
        marker.visible = False


def advance_easter_egg_sequence(key):
    global easter_egg_progress
    if not isinstance(key, str) or easter_egg_active or len(key) != 1 or not key.isalpha():
        return
    key = key.lower()
    if key == EASTER_EGG_SEQUENCE[easter_egg_progress]:
        easter_egg_progress += 1
        if easter_egg_progress == len(EASTER_EGG_SEQUENCE):
            easter_egg_progress = 0
            activate_easter_egg()
    else:
        easter_egg_progress = int(key == EASTER_EGG_SEQUENCE[0])


def trigger_easter_egg_blast():
    if not easter_egg_active or game_state != 'playing':
        return
    blast_flash = Entity(parent=camera.ui, model='circle', color=color.rgba(255/255, 85/255, 25/255, 150/255),
                         scale=(0.08, 0.08), position=(mouse.position[0], mouse.position[1], -0.08))
    blast_flash.animate_scale((0.42, 0.42), duration=0.22, curve=curve.out_quad)
    blast_flash.fade_out(duration=0.22)
    destroy(blast_flash, delay=0.24)
    for bot in list(active_bots):
        if not _bot_alive(bot):
            continue
        explosion = Entity(model='sphere', color=color.orange, unlit=True,
                           scale=0.15, position=bot.root.position + Vec3(0, 1, 0))
        explosion.animate_scale(Vec3(4, 4, 4), duration=0.3, curve=curve.out_quad)
        explosion.fade_out(duration=0.3)
        destroy(explosion, delay=0.32)
        bot.die()


def update_hud():
    if hud_hp_bar_fill and hud_hp_text:
        pct = max(0.0, player_hp / player_max_hp)
        hud_hp_bar_fill.scale_x = max(0.001, pct * 0.316)
        if pct > 0.5:
            hud_hp_bar_fill.color = color.rgb(50/255, 220/255, 70/255)
        elif pct > 0.25:
            hud_hp_bar_fill.color = color.rgb(240/255, 200/255, 40/255)
        else:
            hud_hp_bar_fill.color = color.rgb(240/255, 40/255, 40/255)
        hud_hp_text.text = f"HP: {int(player_hp)} / {int(player_max_hp)} ({int(pct*100)}%)"
    if hud_kills_text:
        hud_kills_text.text = f"BOTS DEFEATED: {kills_count}"


def apply_damage_to_player(amount, attacker=None):
    global player_hp, game_state, nine_lives_count, nine_lives_immunity, nine_lives_blink_timer
    global next_hit_guaranteed_crit

    if game_state != 'playing' or player_hp <= 0 or 'immortal' in match_cheats or nine_lives_immunity > 0:
        return

    if is_blocking:
        if (system_time.monotonic() - block_start_time) <= 0.20:
            next_hit_guaranteed_crit = True
            trigger_camera_shake(0.18, 0.16)
            if attacker is not None and hasattr(attacker, 'stun_timer'):
                attacker.stun_timer = max(attacker.stun_timer, 1.2)
                if _entity_alive(getattr(attacker, 'root', None)):
                    safe_blink(attacker.root, color.gold, duration=0.2)
            _show_ability_banner('PARRY!', color.rgb(255/255, 220/255, 65/255))
        show_block_spark()
        return

    if selected_char == 'death' and random.random() < 0.50:
        trigger_autoblock_effect()
        return
    if selected_char == 'puss' and gatita_remaining > 0 and random.random() < 0.75:
        trigger_autoblock_effect()
        return

    player_hp -= amount
    update_hud()
    safe_blink(player, color.red, duration=0.15)

    if player_hp <= 0:
        if selected_char in ('puss', 'kitty') and nine_lives_active and nine_lives_count > 1:
            nine_lives_count -= 1
            player_hp = player_max_hp
            nine_lives_immunity = 2.0
            nine_lives_blink_timer = 0.0
            update_hud()
            update_nine_lives_hud(life_lost=True)
            safe_blink(player, color.white, duration=0.25)
            return
        if selected_char in ('puss', 'kitty') and nine_lives_active:
            nine_lives_count = 0
            update_nine_lives_hud(dead=True)
        player_hp = 0
        update_hud()
        trigger_game_over()


def trigger_autoblock_effect():
    if autoblock_banner:
        autoblock_banner.visible = True
        invoke(hide_autoblock_banner, delay=0.5)
    if arm_left:
        arm_left.animate_rotation(Vec3(25, 45, -20), duration=0.08)
        invoke(lambda: arm_left.animate_rotation(Vec3(0, 0, 0), duration=0.1) if _entity_alive(arm_left) else None, delay=0.15)
    if weapon_arm:
        weapon_arm.animate_rotation(Vec3(25, -45, 20), duration=0.08)
        invoke(lambda: weapon_arm.animate_rotation(Vec3(0, 0, 0), duration=0.1) if _entity_alive(weapon_arm) else None, delay=0.15)


def hide_autoblock_banner():
    if autoblock_banner:
        autoblock_banner.visible = False


def show_block_spark():
    if block_indicator:
        block_indicator.color = color.yellow
        invoke(lambda: setattr(block_indicator, 'color', color.azure) if block_indicator else None, delay=0.15)


def trigger_game_over(victory=False):
    global game_state, game_over_ui_elems, _whistle_remaining, _whistle_bgm_paused
    global _ult_bgm_paused, _ult_audio_remaining
    if game_state == 'game_over':
        return
    game_state = 'game_over'
    mouse.locked  = False
    mouse.visible = True
    if easter_egg_cursor:
        easter_egg_cursor.visible = False

    if _whistle_audio:
        try:
            _whistle_audio.stop(destroy=False)
        except Exception:
            pass
    _whistle_remaining = 0.0

    if _deathult_audio:
        try:
            _deathult_audio.stop(destroy=False)
        except Exception:
            pass
    _ult_audio_remaining = 0.0

    if bg_music and (_whistle_bgm_paused or _ult_bgm_paused):
        try:
            bg_music.resume()
        except Exception:
            pass
        _whistle_bgm_paused = False
        _ult_bgm_paused = False

    if game_mode == 'multiplayer':
        headline = "VICTORY!" if victory else "DEFEAT!"
        head_col = color.rgb(80/255, 235/255, 120/255) if victory else color.red
        sub_txt = "You defeated Player 2!\nPress [R] for Character Select" if victory else "Player 2 defeated you!\nPress [R] for Character Select"
    else:
        headline = "YOU FELL IN BATTLE!"
        head_col = color.red
        sub_txt = f"Total Bots Defeated: {kills_count}\nPress [R] to Restart"

    t1 = Text(text=headline, origin=(0, 0), scale=3, y=0.1, color=head_col)
    t2 = Text(text=sub_txt, origin=(0, 0), scale=1.5, y=-0.05, color=color.white)
    game_over_ui_elems.extend([t1, t2])
    if game_mode == 'multiplayer':
        def _quick_rematch():
            teardown_gameplay(keep_network=True)
            start_game(selected_char)
        rematch_btn = Button(
            parent=camera.ui, text='REMATCH', scale=(0.24, 0.075), position=(0, -0.20),
            color=color.rgb(45/255, 150/255, 90/255), highlight_color=color.rgb(65/255, 185/255, 115/255),
            on_click=_quick_rematch,
        )
        rematch_btn.text_entity.font = HUD_FONT
        game_over_ui_elems.append(rematch_btn)


def respawn_player():
    global y_velocity, is_grounded, is_blocking, is_attacking
    if not _entity_alive(player) or game_state != 'playing':
        return
    player.position = Vec3(0, 0.1, 0)
    player.rotation = Vec3(0, 0, 0)
    y_velocity = 0.0
    is_grounded = True
    is_blocking = False
    is_attacking = False
    if _entity_alive(camera_pivot):
        camera_pivot.position = player.position + Vec3(0, current_pivot_height, 0)
    respawn_txt = Text(text="RESPAWNED!", origin=(0, 0), scale=2.2, y=0.2, color=color.rgb(80/255, 230/255, 120/255))
    respawn_txt.fade_out(duration=0.5)
    destroy(respawn_txt, delay=0.55)


# =============================================================================
# PLAYER ATTACK & HIT DETECTION
# =============================================================================

def trigger_attack():
    global is_attacking, network_attack_sequence, network_attack_step, combo_step, combo_count, combo_reset_timer
    if is_attacking:
        return
    is_attacking = True

    if combo_reset_timer > 0:
        combo_count += 1
    else:
        combo_count = 1
    combo_reset_timer = COMBO_WINDOW
    num_stages = 4 if selected_char == 'death' else 3
    current_step = combo_step % num_stages
    combo_step = (current_step + 1) % num_stages
    network_attack_step = current_step
    network_attack_sequence += 1
    update_combo_hud()

    if current_step == 0 and _entity_alive(player):
        lunge_pos = player.position + player.forward * 0.42
        lunge_pos.x = clamp(lunge_pos.x, -PLATFORM_HALF + 1.5, PLATFORM_HALF - 1.5)
        lunge_pos.z = clamp(lunge_pos.z, -PLATFORM_HALF + 1.5, PLATFORM_HALF - 1.5)
        player.position = lunge_pos
        player.animate_rotation(Vec3(12, player.rotation_y, player.rotation_z), duration=0.08, curve=curve.linear)

    if selected_char == 'death':
        if current_step == 0:
            if arm_left:
                arm_left.animate_rotation(Vec3(-10, 0, 0), duration=0.09, curve=curve.linear)
                arm_left.animate_position(Vec3(-0.70, 1.82, 0.78), duration=0.09, curve=curve.linear)
            if weapon_arm:
                weapon_arm.animate_rotation(Vec3(-10, 0, 0), duration=0.09, curve=curve.linear)
                weapon_arm.animate_position(Vec3(0.70, 1.82, 0.78), duration=0.09, curve=curve.linear)
        elif current_step == 1:
            if arm_left:
                arm_left.animate_rotation(Vec3(-35, 30, -20), duration=0.09, curve=curve.linear)
                arm_left.animate_position(Vec3(-0.70, 1.82, 0.45), duration=0.09, curve=curve.linear)
            if weapon_arm:
                weapon_arm.animate_rotation(Vec3(-35, -30, 20), duration=0.09, curve=curve.linear)
                weapon_arm.animate_position(Vec3(0.70, 1.82, 0.45), duration=0.09, curve=curve.linear)
        elif current_step == 2:
            if arm_left:
                arm_left.animate_rotation(Vec3(-82, 10, -12), duration=0.09, curve=curve.linear)
                arm_left.animate_position(Vec3(-0.70, 2.02, 0.35), duration=0.09, curve=curve.linear)
            if weapon_arm:
                weapon_arm.animate_rotation(Vec3(-82, -10, 12), duration=0.09, curve=curve.linear)
                weapon_arm.animate_position(Vec3(0.70, 2.02, 0.35), duration=0.09, curve=curve.linear)
        else:
            if _entity_alive(player):
                player.animate_rotation(Vec3(22, player.rotation_y, player.rotation_z), duration=0.09, curve=curve.linear)
                _spawn_ground_sweep_vfx(player.position, player.rotation_y)
            if arm_left:
                arm_left.animate_rotation(Vec3(25, 75, -55), duration=0.10, curve=curve.linear)
                arm_left.animate_position(Vec3(-0.82, 1.18, 0.45), duration=0.10, curve=curve.linear)
            if weapon_arm:
                weapon_arm.animate_rotation(Vec3(25, -75, 55), duration=0.10, curve=curve.linear)
                weapon_arm.animate_position(Vec3(0.82, 1.18, 0.45), duration=0.10, curve=curve.linear)
    elif selected_char == 'perrito':
        if current_step == 0:
            if weapon_arm: weapon_arm.animate_rotation(Vec3(-15, 0, 0), duration=0.07, curve=curve.linear)
            if arm_left: arm_left.animate_rotation(Vec3(-15, 0, 0), duration=0.07, curve=curve.linear)
        elif current_step == 1:
            if weapon_arm: weapon_arm.animate_rotation(Vec3(0, -65, 15), duration=0.07, curve=curve.linear)
            if arm_left: arm_left.animate_rotation(Vec3(4, -45, 10), duration=0.07, curve=curve.linear)
        else:
            if weapon_arm: weapon_arm.animate_rotation(Vec3(-45, 20, -12), duration=0.07, curve=curve.linear)
            if arm_left: arm_left.animate_rotation(Vec3(-28, 15, -8), duration=0.07, curve=curve.linear)
    else:
        if weapon_arm:
            if current_step == 0:
                weapon_arm.animate_rotation(Vec3(-5, 0, 0), duration=0.09, curve=curve.linear)
                weapon_arm.animate_position(Vec3(weapon_arm.x, weapon_arm.y, 0.65), duration=0.09, curve=curve.linear)
            elif current_step == 1:
                weapon_arm.animate_rotation(Vec3(-20, -60, 35), duration=0.09, curve=curve.linear)
                weapon_arm.animate_position(Vec3(weapon_arm.x, weapon_arm.y, 0.30), duration=0.09, curve=curve.linear)
            else:
                weapon_arm.animate_rotation(Vec3(-85, 15, -15), duration=0.09, curve=curve.linear)
                weapon_arm.animate_position(Vec3(weapon_arm.x, weapon_arm.y + 0.22, 0.26), duration=0.09, curve=curve.linear)

    invoke(check_player_attack_hits, is_pierce=(current_step == 0), is_ground_sweep=(selected_char == 'death' and current_step == 3), delay=0.08)
    invoke(reset_attack_arm, delay=0.15)


def reset_attack_arm():
    global is_attacking
    if _entity_alive(player) and not is_blocking:
        player.animate_rotation(Vec3(0, player.rotation_y, player.rotation_z), duration=0.10, curve=curve.linear)
    if selected_char == 'death':
        if arm_left:
            arm_left.animate_rotation(Vec3(0, 0, 0), duration=0.12, curve=curve.linear)
            arm_left.animate_position(Vec3(-0.70, 1.82, 0.0), duration=0.12, curve=curve.linear)
        if weapon_arm:
            weapon_arm.animate_rotation(Vec3(0, 0, 0), duration=0.12, curve=curve.linear)
            weapon_arm.animate_position(Vec3(0.70, 1.82, 0.0), duration=0.12, curve=curve.linear)
    elif selected_char == 'perrito':
        if weapon_arm: weapon_arm.animate_rotation(Vec3(0, 0, 0), duration=0.10, curve=curve.linear)
        if arm_left: arm_left.animate_rotation(Vec3(0, 0, 0), duration=0.10, curve=curve.linear)
    else:
        if weapon_arm:
            weapon_arm.animate_rotation(Vec3(0, 0, 0), duration=0.12, curve=curve.linear)
            weapon_arm.animate_position(Vec3(weapon_arm.x, 1.0, 0.0), duration=0.12, curve=curve.linear)
    is_attacking = False


def check_player_attack_hits(is_pierce=False, is_ground_sweep=False):
    global next_hit_guaranteed_crit
    if not _entity_alive(player) or game_state != 'playing':
        return

    hit_range = 4.2 if selected_char == 'death' else (3.3 if selected_char == 'perrito' else 2.8)
    if is_ground_sweep:
        hit_range += 1.2
        trigger_camera_shake(0.18, 0.16)
    elif is_pierce:
        hit_range += 0.45

    is_airborne = (not is_grounded) or (player.y > 0.05)

    for bot in list(active_bots):
        if not _bot_alive(bot):
            continue
        diff = bot.root.position - player.position
        diff.y = 0
        dist = diff.length()
        if dist <= hit_range:
            facing_dot = player.forward.normalized().dot(diff.normalized()) if dist > 0.01 else 1.0
            if is_ground_sweep or facing_dot > 0.15:
                backstab_crit = (
                    selected_char == 'kitty' and shadow_remaining > 0 and dist > 0.01
                    and bot.root.forward.normalized().dot(diff.normalized()) > 0.25
                )
                is_crit = is_ground_sweep or is_airborne or next_hit_guaranteed_crit or backstab_crit or (random.random() < 0.30) or (facing_dot > 0.90)
                if next_hit_guaranteed_crit:
                    next_hit_guaranteed_crit = False
                damage = player_damage * (1.1 if 'damage' in match_cheats else 1.0)
                if combo_count >= 2:
                    damage *= (1.0 + min(0.50, (combo_count - 1) * 0.05))
                final_damage = damage * (1.8 * (1.15 if is_airborne else 1.0)) if is_crit else damage
                if is_crit:
                    trigger_camera_shake(0.15, 0.14)
                bot.take_damage(final_damage, is_crit=is_crit)
                if dist > 0.01:
                    knockback = 1.15 if is_ground_sweep else (0.95 if is_airborne else (0.75 if is_crit else 0.5))
                    bot.root.position += diff.normalized() * knockback

    def _record_remote_hit(amount, is_crit=False):
        global network_hit_seq, network_last_hit
        if not network_connected or not network_role:
            return
        target_role = 'client' if network_role == 'host' else 'host'
        network_hit_seq += 1
        network_last_hit = {
            'hit_id': f"{match_id}:{network_role}:{network_hit_seq}",
            'match_id': match_id,
            'seq': network_hit_seq,
            'ts': system_time.monotonic(),
            'target_role': target_role,
            'amount': float(amount),
            'crit': bool(is_crit),
        }

    if _entity_alive(remote_player) and network_connected:
        diff = remote_player.position - player.position
        diff.y = 0
        dist = diff.length()
        if dist <= hit_range:
            facing_dot = player.forward.normalized().dot(diff.normalized()) if dist > 0.01 else 1.0
            if is_ground_sweep or facing_dot > 0.15:
                if network_remote_snapshot and network_remote_snapshot.get('gatita_active') and random.random() < 0.75:
                    block_txt = Text(
                        text='BLOCKED!', parent=scene, position=remote_player.position + Vec3(0, 2.3, 0),
                        scale=5.0, color=color.gold, billboard=True, origin=(0, 0),
                    )
                    block_txt.animate_y(block_txt.y + 0.9, duration=0.45)
                    block_txt.fade_out(duration=0.45)
                    destroy(block_txt, delay=0.5)
                    return
                backstab_crit = (
                    selected_char == 'kitty' and shadow_remaining > 0 and dist > 0.01
                    and remote_player.forward.normalized().dot(diff.normalized()) > 0.25
                )
                is_crit = is_ground_sweep or is_airborne or next_hit_guaranteed_crit or backstab_crit or (random.random() < 0.30) or (facing_dot > 0.90)
                if next_hit_guaranteed_crit:
                    next_hit_guaranteed_crit = False
                damage = player_damage * (1.1 if 'damage' in match_cheats else 1.0)
                if combo_count >= 2:
                    damage *= (1.0 + min(0.50, (combo_count - 1) * 0.05))
                final_damage = damage * (1.8 * (1.15 if is_airborne else 1.0)) if is_crit else damage
                if is_crit:
                    trigger_camera_shake(0.15, 0.14)
                spawn_damage_number(remote_player.position, final_damage, is_crit=is_crit)
                _record_remote_hit(final_damage, is_crit=is_crit)
                safe_blink(remote_player, color.red, duration=0.12)
                if dist > 0.01:
                    knockback = 1.15 if is_ground_sweep else (0.95 if is_airborne else (0.75 if is_crit else 0.5))
                    remote_player.position += diff.normalized() * knockback


# =============================================================================
# PAUSE MENU SYSTEM
# =============================================================================

def show_pause_menu():
    global is_paused, pause_ui_elems
    if is_paused:
        return
    is_paused = True
    application.paused = True
    mouse.locked  = False
    mouse.visible = True
    if easter_egg_cursor:
        easter_egg_cursor.visible = False

    overlay = Entity(parent=camera.ui, model='quad', color=color.rgba(12/255, 12/255, 18/255, 200/255),
                     scale=(3, 3), z=0.05, ignore_paused=True)
    border = Entity(parent=camera.ui, model='quad', color=color.rgb(220/255, 45/255, 55/255),
                    scale=(0.45, 0.63), position=(0, 0.01), z=0.04, ignore_paused=True)
    panel = Entity(parent=camera.ui, model='quad', color=color.rgb(18/255, 18/255, 24/255),
                   scale=(0.43, 0.61), position=(0, 0.01), z=0.03, ignore_paused=True)
    title = Text(text='PAUSED', origin=(0, 0), position=(0, 0.22), scale=2.8,
                 color=color.rgb(255/255, 215/255, 60/255), ignore_paused=True)
    sub = Text(text='Game Paused', origin=(0, 0), position=(0, 0.165), scale=1.1,
               color=color.rgb(160/255, 165/255, 180/255), ignore_paused=True)

    def make_pause_btn(label, ypos, fill_col, hover_col, on_click_fn):
        btn = Button(
            text=label, color=fill_col, highlight_color=hover_col, text_color=color.white,
            scale=(0.326, 0.060), position=(0, ypos), z=0.01, text_size=1.05, ignore_paused=True,
        )
        btn.on_click = on_click_fn
        pause_ui_elems.append(btn)

    make_pause_btn('RESUME', 0.08, color.rgb(25/255, 130/255, 70/255), color.rgb(45/255, 175/255, 95/255), hide_pause_menu)
    make_pause_btn('CHANGE CHARACTER', 0.00, color.rgb(180/255, 90/255, 20/255), color.rgb(225/255, 125/255, 30/255), go_to_character_select)
    make_pause_btn('MAIN MENU', -0.08, color.rgb(30/255, 85/255, 170/255), color.rgb(50/255, 120/255, 215/255), go_to_main_menu)
    make_pause_btn('QUIT', -0.16, color.rgb(165/255, 28/255, 38/255), color.rgb(210/255, 45/255, 55/255), application.quit)
    pause_ui_elems.extend([overlay, border, panel, title, sub])


def hide_pause_menu():
    global is_paused, pause_ui_elems
    for elem in pause_ui_elems:
        deep_destroy(elem)
    pause_ui_elems.clear()
    is_paused = False
    application.paused = False
    mouse.locked  = not (easter_egg_active and easter_egg_mouse_unlocked)
    mouse.visible = not mouse.locked
    if easter_egg_cursor:
        easter_egg_cursor.visible = easter_egg_mouse_unlocked


def teardown_gameplay(keep_network=False):
    global player, weapon_arm, arm_left, leg_left, leg_right, body_entity
    global leg_back_l, leg_back_r, tail_entity, weapon_entity, camera_pivot
    global game_state, active_bots, is_paused, pause_ui_elems, is_blocking, is_attacking, walk_time
    global hud_char_name, hud_hp_bar_bg, hud_hp_bar_fill, hud_hp_text
    global hud_dash_text, hud_kills_text, hud_special_perk, hud_controls
    global hud_whistle_icon, hud_whistle_cooldown, hud_ult_icon, hud_ult_cooldown
    global hud_ability_icon, hud_ability_cooldown, hud_combo_text, hud_dps_text
    global block_indicator, autoblock_banner, game_over_ui_elems
    global camera_yaw, camera_pitch
    global easter_egg_progress, easter_egg_active, easter_egg_escape_used
    global easter_egg_mouse_unlocked, easter_egg_map_ui
    global easter_egg_player_marker, easter_egg_bot_markers, easter_egg_cursor
    global training_dummy, network_status_label, remote_player
    global remote_player_data, remote_player_char, remote_hp_bar_fill, remote_name_tag
    global _whistle_remaining, _whistle_bgm_paused, _ult_bgm_paused
    global cam_zoom_delta, cam_fov_delta, remote_fear_label
    global nine_lives_active, nine_lives_used, nine_lives_count, nine_lives_immunity, nine_lives_blink_timer
    global hud_nine_lives_icon, hud_nine_lives_hint
    global cute_eyes_cooldown, gatita_cooldown, gatita_remaining, shadow_cooldown, shadow_remaining
    global therapy_cooldown, therapy_remaining, therapy_aura_ring
    global dummy_damage_total, dummy_dps_window_start, dummy_last_hit_time
    global player_charmed_timer, network_cute_eyes_seq, remote_cute_eyes_seq
    global remote_invis_active, remote_gatita_active, remote_therapy_active, remote_therapy_ring
    global combo_step, combo_count, combo_reset_timer, block_start_time, next_hit_guaranteed_crit
    global cam_shake_time, cam_shake_duration, cam_shake_intensity

    cam_zoom_delta = 0.0
    cam_fov_delta  = 0.0
    teardown_ring_of_fire()

    if _whistle_audio:
        try:
            _whistle_audio.stop(destroy=False)
        except Exception:
            pass
    _whistle_remaining = 0.0
    if bg_music and (_whistle_bgm_paused or _ult_bgm_paused):
        try:
            bg_music.resume()
        except Exception:
            pass
        _whistle_bgm_paused = False
        _ult_bgm_paused = False

    for elem in game_over_ui_elems:
        deep_destroy(elem)
    game_over_ui_elems.clear()

    for elem in pause_ui_elems:
        deep_destroy(elem)
    pause_ui_elems.clear()
    is_paused = False
    application.paused = False

    for bot in list(active_bots):
        if hasattr(bot, 'root') and bot.root:
            deep_destroy(bot.root)
    active_bots.clear()
    training_dummy = None

    if remote_player:
        deep_destroy(remote_player)
        remote_player = None
    remote_player_data = None
    remote_player_char = None
    remote_hp_bar_fill = None
    remote_name_tag = None
    if remote_fear_label:
        deep_destroy(remote_fear_label)
    remote_fear_label = None
    if not keep_network:
        stop_network_session()

    if player:
        deep_destroy(player)
        player = None
    weapon_arm = arm_left = leg_left = leg_right = None
    leg_back_l = leg_back_r = tail_entity = body_entity = weapon_entity = None

    if camera_pivot:
        deep_destroy(camera_pivot)
        camera_pivot = None

    for hud_elem in [hud_char_name, hud_hp_bar_bg, hud_hp_bar_fill, hud_hp_text,
                     hud_dash_text, hud_kills_text, hud_controls,
                     hud_whistle_icon, hud_whistle_cooldown,
                     hud_ability_icon, hud_ability_cooldown,
                     block_indicator, autoblock_banner, hud_combo_text, hud_dps_text]:
        if hud_elem:
            deep_destroy(hud_elem)
    hud_char_name = hud_hp_bar_bg = hud_hp_bar_fill = hud_hp_text = None
    hud_dash_text = hud_kills_text = hud_controls = None
    hud_whistle_icon = hud_whistle_cooldown = None
    hud_ability_icon = hud_ability_cooldown = None
    block_indicator = autoblock_banner = hud_combo_text = hud_dps_text = None

    for nl_elem in list(hud_nine_lives_ui):
        deep_destroy(nl_elem)
    hud_nine_lives_ui.clear()
    hud_nine_lives_icons.clear()
    hud_nine_lives_scratches.clear()
    hud_nine_lives_icon = hud_nine_lives_hint = None

    for obs in list(arena_obstacles):
        deep_destroy(obs.get('entity'))
    arena_obstacles.clear()

    if network_status_label:
        deep_destroy(network_status_label)
        network_status_label = None

    for egg_elem in easter_egg_map_ui:
        if egg_elem:
            deep_destroy(egg_elem)
    easter_egg_map_ui.clear()
    if easter_egg_cursor:
        deep_destroy(easter_egg_cursor)
    easter_egg_player_marker = None
    easter_egg_bot_markers = []
    easter_egg_cursor = None
    easter_egg_progress = 0
    easter_egg_active = False
    easter_egg_escape_used = False
    easter_egg_mouse_unlocked = False

    is_blocking = is_attacking = False
    walk_time = 0.0
    camera_yaw = 0.0
    camera_pitch = 3.0
    camera.parent = scene
    camera.position = (0, 1.2, -6.0)
    camera.rotation = (0, 0, 0)
    mouse.locked = False
    mouse.visible = True


def go_to_character_select():
    global game_state, player_hp, network_local_snapshot
    teardown_gameplay(keep_network=(game_mode == 'multiplayer'))
    player_hp = 100.0
    game_state = 'selection'
    if network_role:
        with network_snapshot_lock:
            network_local_snapshot['hp'] = 100.0
            network_local_snapshot['ko'] = False
            network_local_snapshot['state'] = 'selection'
    setup_selection_menu()


def go_to_main_menu():
    teardown_gameplay()
    show_main_menu()


# =============================================================================
# DEATH'S WHISTLE ABILITY
# =============================================================================
_whistle_cooldown       = 0.0
_WHISTLE_COOLDOWN       = 15.0
_whistle_label          = None
_whistle_remaining      = 0.0
_whistle_bgm_paused     = False
WHISTLE_TERROR_RADIUS   = 20.0
_whistle_audio          = _safe_load_audio('whistle.mp3')


def play_death_whistle():
    global _whistle_cooldown, _whistle_remaining, _whistle_bgm_paused
    if _whistle_cooldown > 0 or _whistle_remaining > 0:
        return
    _whistle_cooldown = _WHISTLE_COOLDOWN
    audio_len = getattr(_whistle_audio, 'length', 0)
    _whistle_remaining = audio_len if (audio_len and audio_len > 1.0) else 5.5

    if bg_music and not _whistle_bgm_paused:
        try:
            bg_music.pause()
            _whistle_bgm_paused = True
        except Exception:
            pass

    if _whistle_audio:
        try:
            _whistle_audio.stop(destroy=False)
            _whistle_audio.play()
        except Exception:
            pass

    if arm_left:
        arm_left.animate_rotation(Vec3(0, 0, 0), duration=0.15)
    if weapon_arm:
        weapon_arm.animate_rotation(Vec3(0, 0, 0), duration=0.15)
    update_whistle_hud()
    _show_ability_banner('WHISTLE OF DEATH - FEAR EFFECT ACTIVE', color.rgb(210/255, 60/255, 255/255))


def update_whistle_hud():
    if not hud_whistle_icon or not hud_whistle_cooldown:
        return
    cooldown_ratio = clamp(_whistle_cooldown / _WHISTLE_COOLDOWN, 0.0, 1.0)
    hud_whistle_cooldown.visible = cooldown_ratio > 0
    hud_whistle_cooldown.scale_y = max(0.001, WHISTLE_ICON_SIZE * cooldown_ratio)


# =============================================================================
# DEATH'S ULTIMATE ABILITY: RING OF FIRE
# =============================================================================
_ult_cooldown           = 0.0
_ULT_COOLDOWN           = 32.0
_ring_of_fire_active    = False
_ring_of_fire_center    = Vec3(0, 0, 0)
_ring_of_fire_len       = 26.0
_ring_of_fire_wid       = 16.0
_ring_of_fire_yaw       = 0.0
_ring_of_fire_fwd       = Vec3(0, 0, 1)
_ring_of_fire_right     = Vec3(1, 0, 0)
_ring_of_fire_remaining = 0.0
_RING_OF_FIRE_DURATION  = 16.0
_ring_of_fire_target    = None
_ring_of_fire_entities  = []
_ring_of_fire_embers    = []
_deathult_audio         = _safe_load_audio('deathult.ogg') or _safe_load_audio('deathult.weba')
_ult_bgm_paused         = False
_ult_audio_remaining    = 0.0


def update_ult_hud():
    if not hud_ult_icon or not hud_ult_cooldown:
        return
    cooldown_ratio = clamp(_ult_cooldown / _ULT_COOLDOWN, 0.0, 1.0)
    hud_ult_cooldown.visible = cooldown_ratio > 0
    hud_ult_cooldown.scale_y = max(0.001, ULT_ICON_SIZE * cooldown_ratio)


def update_ability_hud():
    if not hud_ability_icon or not hud_ability_cooldown:
        return
    cooldown_ratio = clamp(cute_eyes_cooldown / CUTE_EYES_COOLDOWN, 0.0, 1.0)
    hud_ability_cooldown.visible = cooldown_ratio > 0
    hud_ability_cooldown.scale_y = max(0.001, ABILITY_ICON_SIZE * cooldown_ratio)


def cast_death_ult():
    global _ult_cooldown, _ring_of_fire_active, _ring_of_fire_center, _ring_of_fire_remaining
    global _ring_of_fire_target, _ring_of_fire_fwd, _ring_of_fire_right, _ring_of_fire_yaw
    global _ult_bgm_paused, _ult_audio_remaining, network_ult_sequence

    if _ult_cooldown > 0 or _ring_of_fire_active or not _entity_alive(player) or game_state != 'playing':
        return

    _ult_cooldown = _ULT_COOLDOWN
    network_ult_sequence += 1
    _ring_of_fire_active = True
    _ring_of_fire_remaining = _RING_OF_FIRE_DURATION

    audio_dur = getattr(_deathult_audio, 'length', 0)
    _ult_audio_remaining = audio_dur if (audio_dur and audio_dur > 1.0) else 10.0

    if bg_music and not _ult_bgm_paused:
        try:
            bg_music.pause()
            _ult_bgm_paused = True
        except Exception:
            pass

    if _deathult_audio:
        try:
            _deathult_audio.stop(destroy=False)
            _deathult_audio.play()
        except Exception as _e:
            print(f'[audio] Could not play deathult: {_e}')

    closest_enemy = None
    closest_dist = 999.0
    for bot in active_bots:
        if _bot_alive(bot):
            d = (bot.root.position - player.position).length()
            if d < closest_dist:
                closest_dist = d
                closest_enemy = bot

    if _entity_alive(remote_player) and network_connected:
        rd = (remote_player.position - player.position).length()
        if rd < closest_dist:
            closest_dist = rd
            closest_enemy = remote_player

    _ring_of_fire_target = closest_enemy

    if closest_enemy and closest_dist < 28.0:
        target_pos = closest_enemy.root.position if hasattr(closest_enemy, 'root') else closest_enemy.position
        _ring_of_fire_center = Vec3(
            clamp((player.x + target_pos.x) * 0.5, -7.0, 7.0), 0.0,
            clamp((player.z + target_pos.z) * 0.5, -7.0, 7.0),
        )
        axis = target_pos - player.position
        axis.y = 0
        _ring_of_fire_fwd = axis.normalized() if axis.length() > 0.01 else player.forward.normalized()
    else:
        _ring_of_fire_fwd = player.forward.normalized()
        _ring_of_fire_center = player.position + _ring_of_fire_fwd * 4.0
        _ring_of_fire_center.x = clamp(_ring_of_fire_center.x, -7.0, 7.0)
        _ring_of_fire_center.y = 0.0
        _ring_of_fire_center.z = clamp(_ring_of_fire_center.z, -7.0, 7.0)

    _ring_of_fire_right = Vec3(_ring_of_fire_fwd.z, 0, -_ring_of_fire_fwd.x)
    _ring_of_fire_yaw = math.degrees(math.atan2(_ring_of_fire_fwd.x, _ring_of_fire_fwd.z))

    if arm_left:
        arm_left.animate_rotation(Vec3(25, 45, -20), duration=0.12)
        arm_left.animate_position(Vec3(-0.35, 1.82, 0.40), duration=0.12)
    if weapon_arm:
        weapon_arm.animate_rotation(Vec3(25, -45, 20), duration=0.12)
        weapon_arm.animate_position(Vec3(0.35, 1.82, 0.40), duration=0.12)

    clash_point = player.position + Vec3(0, 1.82, 0.45)
    ember_tex = _safe_tex('flame_ember.png')
    for _ in range(16):
        spark = Entity(
            model='quad', texture=ember_tex,
            color=color.rgb(255/255, random.uniform(160, 255)/255, random.uniform(200, 255)/255),
            scale=random.uniform(0.12, 0.26), position=clash_point, double_sided=True,
        )
        s_dir = Vec3(random.uniform(-1, 1), random.uniform(-0.3, 1), random.uniform(-1, 1)).normalized()
        spark.animate_position(spark.position + s_dir * random.uniform(1.2, 2.8), duration=0.35, curve=curve.out_quad)
        spark.fade_out(duration=0.30, delay=0.08)
        destroy(spark, delay=0.45)

    update_ult_hud()
    invoke(_ignite_ring_of_fire, delay=0.15)


def _spawn_remote_ring_of_fire(cx, cz, yaw):
    global _ring_of_fire_active, _ring_of_fire_center, _ring_of_fire_remaining
    global _ring_of_fire_target, _ring_of_fire_fwd, _ring_of_fire_right, _ring_of_fire_yaw

    if _ring_of_fire_active or not _entity_alive(player) or game_state != 'playing':
        return
    _ring_of_fire_active = True
    _ring_of_fire_remaining = _RING_OF_FIRE_DURATION
    _ring_of_fire_center = Vec3(cx, 0.0, cz)
    _ring_of_fire_yaw = yaw
    _ring_of_fire_fwd = Vec3(math.sin(math.radians(yaw)), 0, math.cos(math.radians(yaw)))
    _ring_of_fire_right = Vec3(_ring_of_fire_fwd.z, 0, -_ring_of_fire_fwd.x)
    _ring_of_fire_target = remote_player
    _ignite_ring_of_fire(skip_arm_anim=True)


def _ignite_ring_of_fire(skip_arm_anim=False):
    global _ring_of_fire_entities, _ring_of_fire_embers
    if not _ring_of_fire_active or not _entity_alive(player):
        return

    if not skip_arm_anim:
        if arm_left:
            arm_left.animate_rotation(Vec3(-20, -50, 20), duration=0.25)
            arm_left.animate_position(Vec3(-0.70, 1.82, 0.0), duration=0.25)
        if weapon_arm:
            weapon_arm.animate_rotation(Vec3(-20, 50, -20), duration=0.25)
            weapon_arm.animate_position(Vec3(0.70, 1.82, 0.0), duration=0.25)
        invoke(reset_attack_arm, delay=0.45)

    L = _ring_of_fire_len
    W = _ring_of_fire_wid
    R = (L**2 + W**2) / (2.0 * W)
    decal_tex = _safe_tex('flame_lentil_decal.png')
    ember_tex = _safe_tex('flame_ember.png')
    tongue_tex = _safe_tex('flame_tongue.png')

    floor_decal = Entity(
        model='quad', texture=decal_tex,
        position=_ring_of_fire_center + Vec3(0, 0.03, 0),
        rotation=(90, -_ring_of_fire_yaw + 90, 0),
        scale=(L * 2.27, W * 3.70), color=color.white, double_sided=True,
    )
    inner_glow = Entity(
        model='quad', texture=decal_tex,
        position=_ring_of_fire_center + Vec3(0, 0.04, 0),
        rotation=(90, -_ring_of_fire_yaw + 90, 0),
        scale=(L * 2.20, W * 3.55), color=color.rgb(255/255, 120/255, 230/255), double_sided=True,
    )
    _ring_of_fire_entities.extend([floor_decal, inner_glow])

    NUM_PILLARS = 68
    for i in range(NUM_PILLARS):
        u = i * (2.0 * math.pi / NUM_PILLARS)
        lx = L * math.cos(u)
        val = max(0.0001, R**2 - lx**2)
        if 0 <= u <= math.pi:
            lz = math.sqrt(val) - (R - W)
            dlz_dlx = -lx / math.sqrt(val)
        else:
            lz = -(math.sqrt(val) - (R - W))
            dlz_dlx = lx / math.sqrt(val)

        pillar_pos = _ring_of_fire_center + _ring_of_fire_fwd * lx + _ring_of_fire_right * lz
        tangent_vec = _ring_of_fire_fwd + _ring_of_fire_right * dlz_dlx
        tangent_yaw = math.degrees(math.atan2(tangent_vec.x, tangent_vec.z))

        layers = [
            (ember_tex, color.rgb(255/255, 140/255, 240/255), (2.6, 1.1), 0.55, 0.0, u * 3.0),
            (tongue_tex, color.rgb(random.uniform(240, 255)/255, random.uniform(30, 65)/255, random.uniform(140, 220)/255),
             (2.2, random.uniform(5.5, 7.5)), None, random.uniform(-4, 4), u * 3.0),
            (tongue_tex, color.rgb(1.0, random.uniform(35, 75)/255, random.uniform(70, 120)/255),
             (1.9, random.uniform(4.2, 5.8)), None, 0.0, u * 3.0 + 1.2),
            (tongue_tex, color.rgb(1.0, random.uniform(210, 245)/255, random.uniform(230, 255)/255),
             (1.5, random.uniform(3.0, 4.4)), None, 0.0, u * 3.0 + 2.4),
        ]
        for tex, col, sc, y_pos, rz, phase in layers:
            sy = sc[1]
            ent = Entity(
                model='quad', texture=tex, color=col, scale=(sc[0], sy),
                position=pillar_pos + Vec3(0, y_pos if y_pos is not None else sy * 0.48, 0),
                rotation=(0, tangent_yaw + random.uniform(-15, 15), rz), double_sided=True,
            )
            ent.base_scale_y = sy
            ent.base_rot_z = rz
            ent.flicker_phase = phase
            _ring_of_fire_entities.append(ent)

    _ring_of_fire_embers.clear()
    for _ in range(48):
        u_emb = random.uniform(0, 2 * math.pi)
        emb_lx = L * math.cos(u_emb)
        emb_val = max(0.0001, R**2 - emb_lx**2)
        emb_lz = (math.sqrt(emb_val) - (R - W)) if 0 <= u_emb <= math.pi else -(math.sqrt(emb_val) - (R - W))
        e_pos = _ring_of_fire_center + _ring_of_fire_fwd * emb_lx + _ring_of_fire_right * emb_lz + Vec3(0, random.uniform(0.2, 5.5), 0)
        ember = Entity(model='quad', texture=ember_tex,
                       color=color.rgb(255/255, random.uniform(130, 220)/255, random.uniform(200, 255)/255),
                       scale=random.uniform(0.14, 0.30), position=e_pos, double_sided=True)
        _ring_of_fire_embers.append({
            'entity': ember, 'u': u_emb,
            'speed': random.uniform(2.8, 5.0),
            'sway_freq': random.uniform(3.5, 7.0),
            'sway_amp': random.uniform(0.15, 0.35),
        })
        _ring_of_fire_entities.append(ember)

    banner_title = Text(text="RING OF FIRE", origin=(0, 0), position=(0, 0.25), scale=2.7,
                        color=color.rgb(255/255, 90/255, 210/255), font=HUD_FONT, parent=camera.ui)
    banner_sub = Text(text="1v1 LOCKED DUEL", origin=(0, 0), position=(0, 0.17), scale=1.35,
                      color=color.rgb(255/255, 50/255, 120/255), font=HUD_FONT, parent=camera.ui)
    banner_title.animate_scale(3.3, duration=0.25, curve=curve.out_back)
    banner_title.fade_out(duration=0.6, delay=1.8)
    banner_sub.fade_out(duration=0.6, delay=1.8)
    destroy(banner_title, delay=2.5)
    destroy(banner_sub, delay=2.5)


def update_ring_of_fire(dt):
    global _ult_cooldown, _ring_of_fire_active, _ring_of_fire_remaining
    if _ult_cooldown > 0:
        _ult_cooldown = max(0.0, _ult_cooldown - dt)
        update_ult_hud()
    if not _ring_of_fire_active:
        return
    _ring_of_fire_remaining -= dt
    if _ring_of_fire_remaining <= 0 or (
        _ring_of_fire_target and hasattr(_ring_of_fire_target, 'is_dead') and _ring_of_fire_target.is_dead
    ):
        extinguish_ring_of_fire()
        return

    t = time.time()
    L = _ring_of_fire_len
    W = _ring_of_fire_wid
    R = (L**2 + W**2) / (2.0 * W)

    for ent in _ring_of_fire_entities:
        if hasattr(ent, 'base_scale_y') and _entity_alive(ent):
            flicker = math.sin(t * 14.0 + ent.flicker_phase)
            ent.scale_y = ent.base_scale_y * (1.0 + 0.16 * flicker)
            if hasattr(ent, 'base_rot_z'):
                ent.rotation_z = ent.base_rot_z + 3.8 * math.sin(t * 9.0 + ent.flicker_phase)

    for item in _ring_of_fire_embers:
        ember = item['entity']
        if _entity_alive(ember):
            ember.y += item['speed'] * dt
            sway = math.sin(t * item['sway_freq'] + item['u']) * item['sway_amp']
            u_e = item['u']
            emb_lx = L * math.cos(u_e)
            emb_val = max(0.0001, R**2 - emb_lx**2)
            emb_lz = (math.sqrt(emb_val) - (R - W)) if 0 <= u_e <= math.pi else -(math.sqrt(emb_val) - (R - W))
            pos_e = _ring_of_fire_center + _ring_of_fire_fwd * (emb_lx + sway) + _ring_of_fire_right * (emb_lz + sway)
            ember.x, ember.z = pos_e.x, pos_e.z
            if ember.y > 6.5:
                ember.y = random.uniform(0.1, 0.5)
                item['u'] = random.uniform(0, 2 * math.pi)

    if _entity_alive(player):
        diff_p = player.position - _ring_of_fire_center
        diff_p.y = 0
        lx_p = diff_p.dot(_ring_of_fire_fwd)
        lz_p = diff_p.dot(_ring_of_fire_right)
        abs_lx = abs(lx_p)
        max_lz = math.sqrt(max(0.0001, R**2 - abs_lx**2)) - (R - W) if abs_lx < L else 0.0
        clamped = False
        if abs_lx > L - 0.7:
            lx_p = math.copysign(L - 0.7, lx_p)
            clamped = True
        if max_lz > 0.6 and abs(lz_p) > max_lz - 0.6:
            lz_p = math.copysign(max_lz - 0.7, lz_p)
            clamped = True
        if clamped:
            player.position = _ring_of_fire_center + _ring_of_fire_fwd * lx_p + _ring_of_fire_right * lz_p


def extinguish_ring_of_fire():
    global _ring_of_fire_active, _ring_of_fire_entities, _ring_of_fire_embers
    global _ult_bgm_paused, _ult_audio_remaining
    _ring_of_fire_active = False
    if _deathult_audio:
        try:
            _deathult_audio.stop(destroy=False)
        except Exception:
            pass
    _ult_audio_remaining = 0.0
    if bg_music and _ult_bgm_paused and not _whistle_bgm_paused:
        try:
            bg_music.resume()
        except Exception:
            pass
        _ult_bgm_paused = False
    for ent in list(_ring_of_fire_entities):
        if _entity_alive(ent) and hasattr(ent, 'fade_out'):
            try:
                ent.fade_out(duration=0.5)
                destroy(ent, delay=0.55)
            except Exception:
                deep_destroy(ent)
        elif ent:
            deep_destroy(ent)
    _ring_of_fire_entities.clear()
    _ring_of_fire_embers.clear()


def teardown_ring_of_fire():
    global _ring_of_fire_active, _ring_of_fire_entities, _ring_of_fire_embers
    global _ring_of_fire_remaining, _ring_of_fire_target, hud_ult_icon, hud_ult_cooldown
    global _ult_bgm_paused, _ult_audio_remaining
    _ring_of_fire_active = False
    _ring_of_fire_remaining = 0.0
    _ring_of_fire_target = None
    if _deathult_audio:
        try:
            _deathult_audio.stop(destroy=False)
        except Exception:
            pass
    _ult_audio_remaining = 0.0
    if bg_music and _ult_bgm_paused and not _whistle_bgm_paused:
        try:
            bg_music.resume()
        except Exception:
            pass
        _ult_bgm_paused = False
    for ent in list(_ring_of_fire_entities):
        deep_destroy(ent)
    _ring_of_fire_entities.clear()
    _ring_of_fire_embers.clear()
    if hud_ult_icon:
        deep_destroy(hud_ult_icon)
    if hud_ult_cooldown:
        deep_destroy(hud_ult_cooldown)
    hud_ult_icon = hud_ult_cooldown = None


# =============================================================================
# INPUT HANDLER
# =============================================================================

def input(key):
    global is_blocking, game_state, y_velocity, is_grounded
    global easter_egg_escape_used, easter_egg_mouse_unlocked, easter_egg_cursor
    global cam_zoom_delta, cam_fov_delta, block_start_time

    if control_capture_action:
        _finish_control_remap(key)
        return

    if cheat_panel_open:
        global cheat_code_input
        if key == 'escape':
            _clear_cheat_panel()
        elif not cheat_input_focused:
            return
        elif key == 'backspace':
            cheat_code_input = cheat_code_input[:-1]
            if cheat_panel_input_entity:
                cheat_panel_input_entity.text = cheat_code_input + '_'
        elif key in ('enter', 'return'):
            if cheat_panel_submit_callback:
                cheat_panel_submit_callback()
        elif len(key) == 1 and (key.isalnum() or key in '-_'):
            cheat_code_input += key.lower()
            if cheat_panel_input_entity:
                cheat_panel_input_entity.text = cheat_code_input + '_'
        return

    if game_state == 'game_over' and key == 'r':
        go_to_character_select()
        return

    if key == 'escape':
        if game_state == 'playing':
            if easter_egg_active and not easter_egg_escape_used:
                easter_egg_escape_used = True
                easter_egg_mouse_unlocked = True
                mouse.locked = False
                mouse.visible = True
                if easter_egg_cursor:
                    easter_egg_cursor.visible = True
                return
            if is_paused:
                hide_pause_menu()
            else:
                show_pause_menu()
        elif game_state in ('join_menu', 'host_menu'):
            stop_network_session()
            show_multiplayer_menu()
        elif game_state == 'settings_menu':
            show_main_menu()
        elif game_state in ('singleplayer_menu', 'multiplayer_menu'):
            show_play_menu()
        elif game_state == 'play_menu':
            show_main_menu()
        elif game_state == 'selection':
            return_from_character_selection()
        return

    if game_state == 'join_menu':
        global menu_join_address
        if key == 'backspace':
            menu_join_address = menu_join_address[:-1]
            _refresh_join_address()
        elif key in ('enter', 'return'):
            connect_to_host()
        elif len(key) == 1 and (key.isalnum() or key in '.-:'):
            menu_join_address += key
            _refresh_join_address()
        return

    if game_state != 'playing' or is_paused:
        return

    if easter_egg_active and easter_egg_mouse_unlocked and key == 'left mouse down':
        trigger_easter_egg_blast()
        return

    advance_easter_egg_sequence(key)

    if key == controls['block']:
        is_blocking = True
        block_start_time = system_time.monotonic()
        if _entity_alive(player):
            player.animate_rotation(Vec3(-6, player.rotation_y, player.rotation_z), duration=0.1)
        if selected_char == 'death':
            if arm_left:
                arm_left.animate_rotation(Vec3(25, 45, -20), duration=0.1)
                arm_left.animate_position(Vec3(-0.42, 1.82, 0.40), duration=0.1)
            if weapon_arm:
                weapon_arm.animate_rotation(Vec3(25, -45, 20), duration=0.1)
                weapon_arm.animate_position(Vec3(0.42, 1.82, 0.40), duration=0.1)
        elif selected_char == 'perrito':
            if weapon_arm: weapon_arm.animate_rotation(Vec3(10, -45, 30), duration=0.1)
            if arm_left: arm_left.animate_rotation(Vec3(-10, 0, 0), duration=0.1)
        else:
            if weapon_arm: weapon_arm.animate_rotation(Vec3(25, -45, 20), duration=0.1)
        if block_indicator:
            block_indicator.visible = True

    block_release = (
        controls['block'][:-4] + 'up'
        if controls['block'].endswith('down')
        else f"{controls['block']} up"
    )
    if key == block_release:
        is_blocking = False
        if _entity_alive(player):
            player.animate_rotation(Vec3(0, player.rotation_y, player.rotation_z), duration=0.1)
        if selected_char == 'death':
            if arm_left:
                arm_left.animate_rotation(Vec3(0, 0, 0), duration=0.1)
                arm_left.animate_position(Vec3(-0.70, 1.82, 0.0), duration=0.1)
            if weapon_arm:
                weapon_arm.animate_rotation(Vec3(0, 0, 0), duration=0.1)
                weapon_arm.animate_position(Vec3(0.70, 1.82, 0.0), duration=0.1)
        elif selected_char == 'perrito':
            if weapon_arm: weapon_arm.animate_rotation(Vec3(0, 0, 0), duration=0.1)
            if arm_left: arm_left.animate_rotation(Vec3(0, 0, 0), duration=0.1)
        else:
            if weapon_arm: weapon_arm.animate_rotation(Vec3(0, 0, 0), duration=0.1)
        if block_indicator:
            block_indicator.visible = False

    if key == controls['attack'] and not is_blocking:
        trigger_attack()
    if key == controls['dash'] and not is_blocking:
        do_dash()
    if key == controls['jump'] and is_grounded and not is_blocking:
        y_velocity = JUMP_FORCE * 1.45 if selected_char in ('death', 'puss', 'kitty') else JUMP_FORCE
        is_grounded = False
    if key == controls['ability']:
        if selected_char == 'death':
            play_death_whistle()
        elif selected_char in ('puss', 'perrito'):
            cast_cute_eyes()
    if key == controls.get('ability2', 'q') and selected_char in ('puss', 'kitty'):
        activate_nine_lives()
    if key == controls.get('ult', 'x') or key == 'x':
        if selected_char == 'death':
            cast_death_ult()
        elif selected_char == 'puss':
            cast_gatita_blade()
        elif selected_char == 'kitty':
            cast_shadow_step()
        elif selected_char == 'perrito':
            cast_therapy_aura()

    if key == 'scroll up':
        cam_zoom_delta = clamp(cam_zoom_delta + 0.6, -7.0, 2.8)
        cam_fov_delta  = clamp(cam_fov_delta - 3.5, -24.0, 36.0)
        camera.z, camera.fov = cam_base_z + cam_zoom_delta, cam_base_fov + cam_fov_delta
    elif key == 'scroll down':
        cam_zoom_delta = clamp(cam_zoom_delta - 0.6, -7.0, 2.8)
        cam_fov_delta  = clamp(cam_fov_delta + 3.5, -24.0, 36.0)
        camera.z, camera.fov = cam_base_z + cam_zoom_delta, cam_base_fov + cam_fov_delta
    elif key == 'middle mouse down':
        cam_zoom_delta = cam_fov_delta = 0.0
        camera.z, camera.fov = cam_base_z, cam_base_fov


# =============================================================================
# DASH MECHANIC & COLLISIONS
# =============================================================================

def do_dash():
    global dash_cooldown
    if dash_cooldown > 0 or not _entity_alive(player):
        return
    dash_cooldown = DASH_COOLDOWN
    dash_multiplier = 1.3 if 'speed' in match_cheats else 1.0
    next_pos = player.position + player.forward * DASH_FORCE * dash_multiplier
    next_pos.x = clamp(next_pos.x, -PLATFORM_HALF - 1.5, PLATFORM_HALF + 1.5)
    next_pos.z = clamp(next_pos.z, -PLATFORM_HALF - 1.5, PLATFORM_HALF + 1.5)
    player.position = next_pos
    trigger_camera_shake(0.08, 0.10)


def resolve_collisions():
    if game_state != 'playing' or not _entity_alive(player):
        return
    player_radius = 0.75 if selected_char == 'death' else 0.50

    for bot in active_bots:
        if not _bot_alive(bot):
            continue
        diff = player.position - bot.root.position
        diff.y = 0
        dist = diff.length()
        min_dist = player_radius + 0.50
        if 0.0001 < dist < min_dist:
            push = min_dist - dist
            norm = diff.normalized()
            player.position += norm * (push * 0.55)
            bot.root.position -= norm * (push * 0.45)

    num_bots = len(active_bots)
    for i in range(num_bots):
        b1 = active_bots[i]
        if not _bot_alive(b1):
            continue
        for j in range(i + 1, num_bots):
            b2 = active_bots[j]
            if not _bot_alive(b2):
                continue
            diff = b1.root.position - b2.root.position
            diff.y = 0
            dist = diff.length()
            if 0.0001 < dist < 1.05:
                push = (1.05 - dist) * 0.5
                norm = diff.normalized()
                b1.root.position += norm * push
                b2.root.position -= norm * push

    if _entity_alive(remote_player) and network_connected:
        r_rad = 0.75 if remote_player_char == 'death' else 0.50
        diff = player.position - remote_player.position
        diff.y = 0
        dist = diff.length()
        min_dist = player_radius + r_rad
        if 0.0001 < dist < min_dist:
            push = min_dist - dist
            norm = diff.normalized()
            player.position += norm * (push * 0.5)
            remote_player.position -= norm * (push * 0.5)

        for bot in active_bots:
            if not _bot_alive(bot):
                continue
            b_diff = remote_player.position - bot.root.position
            b_diff.y = 0
            b_dist = b_diff.length()
            b_min = r_rad + 0.50
            if 0.0001 < b_dist < b_min:
                norm = b_diff.normalized()
                remote_player.position += norm * ((b_min - b_dist) * 0.5)
                bot.root.position -= norm * ((b_min - b_dist) * 0.5)

    for obs in arena_obstacles:
        ox, oz, orad = obs['x'], obs['z'], obs['radius']
        obs_pos = Vec3(ox, 0, oz)
        diff = player.position - obs_pos
        diff.y = 0
        dist = diff.length()
        min_d = player_radius + orad
        if 0.0001 < dist < min_d:
            player.position += diff.normalized() * (min_d - dist)
        for bot in active_bots:
            if not _bot_alive(bot):
                continue
            b_diff = bot.root.position - obs_pos
            b_diff.y = 0
            b_dist = b_diff.length()
            b_min = 0.50 + orad
            if 0.0001 < b_dist < b_min:
                bot.root.position += b_diff.normalized() * (b_min - b_dist)
        if _entity_alive(remote_player) and network_connected:
            r_rad = 0.75 if remote_player_char == 'death' else 0.50
            r_diff = remote_player.position - obs_pos
            r_diff.y = 0
            r_dist = r_diff.length()
            r_min = r_rad + orad
            if 0.0001 < r_dist < r_min:
                remote_player.position += r_diff.normalized() * (r_min - r_dist)


# =============================================================================
# MAIN UPDATE LOOP
# =============================================================================
camera_yaw   = 0.0
camera_pitch = 3.0


def update():
    global dash_cooldown, camera_yaw, camera_pitch, y_velocity, is_grounded, walk_time
    global bot_respawn_timer, _whistle_cooldown, _whistle_remaining, _whistle_bgm_paused
    global _ult_audio_remaining, _ult_bgm_paused, network_local_snapshot
    global nine_lives_immunity, nine_lives_blink_timer
    global cute_eyes_cooldown, gatita_cooldown, gatita_remaining, shadow_cooldown, shadow_remaining
    global therapy_cooldown, therapy_remaining, therapy_aura_ring, player_hp, player_charmed_timer
    global combo_step, combo_count, combo_reset_timer, cam_shake_time

    dt = time.dt
    process_network_events()

    if game_state in (
        'splash', 'main_menu', 'play_menu', 'singleplayer_menu', 'multiplayer_menu',
        'settings_menu', 'host_menu', 'join_menu',
    ):
        if game_state == 'splash':
            return
        panorama_angle = (time.time() * 0.035) % (2 * math.pi)
        if menu_camera_pivot:
            menu_camera_pivot.rotation_y = -math.degrees(panorama_angle)
        return

    if _whistle_cooldown > 0:
        _whistle_cooldown = max(0.0, _whistle_cooldown - dt)
        update_whistle_hud()
    if _whistle_remaining > 0:
        _whistle_remaining = max(0.0, _whistle_remaining - dt)
        if _whistle_remaining <= 0 and _whistle_bgm_paused and bg_music:
            try:
                bg_music.resume()
            except Exception:
                pass
            _whistle_bgm_paused = False

    update_ring_of_fire(dt)

    if _ult_audio_remaining > 0:
        _ult_audio_remaining = max(0.0, _ult_audio_remaining - dt)
        if _ult_audio_remaining <= 0 and _ult_bgm_paused and bg_music and not _whistle_bgm_paused:
            try:
                bg_music.resume()
            except Exception:
                pass
            _ult_bgm_paused = False

    if game_state == 'selection':
        if preview_pivot:
            preview_pivot.rotation_y += dt * 45.0
        if network_role:
            with network_snapshot_lock:
                network_local_snapshot['match_id'] = match_id
                network_local_snapshot['char'] = str(selected_preview_key)
                network_local_snapshot['state'] = 'selection'
                network_local_snapshot['hp'] = 100.0
                network_local_snapshot['ko'] = False
        return

    if game_state != 'playing' or not _entity_alive(player):
        return

    if cute_eyes_cooldown > 0:
        cute_eyes_cooldown = max(0.0, cute_eyes_cooldown - dt)
        update_ability_hud()
    if gatita_cooldown > 0:
        gatita_cooldown = max(0.0, gatita_cooldown - dt)
    if gatita_remaining > 0:
        gatita_remaining = max(0.0, gatita_remaining - dt)
        if gatita_remaining <= 0 and _entity_alive(weapon_entity):
            weapon_entity.color = color.rgb(225/255, 235/255, 245/255)
    if shadow_cooldown > 0:
        shadow_cooldown = max(0.0, shadow_cooldown - dt)
    if shadow_remaining > 0:
        shadow_remaining = max(0.0, shadow_remaining - dt)
        if shadow_remaining <= 0:
            _set_entity_alpha(player, 1.0)
    if therapy_cooldown > 0:
        therapy_cooldown = max(0.0, therapy_cooldown - dt)
    if therapy_remaining > 0:
        therapy_remaining = max(0.0, therapy_remaining - dt)
        if 0 < player_hp < player_max_hp:
            player_hp = min(player_max_hp, player_hp + THERAPY_HEAL_RATE * dt)
            update_hud()
        if therapy_remaining <= 0 and therapy_aura_ring:
            deep_destroy(therapy_aura_ring)
            therapy_aura_ring = None
    if player_charmed_timer > 0:
        player_charmed_timer = max(0.0, player_charmed_timer - dt)
    if combo_reset_timer > 0:
        combo_reset_timer = max(0.0, combo_reset_timer - dt)
        if combo_reset_timer <= 0:
            combo_step = combo_count = 0
            update_combo_hud()

    if cam_shake_time > 0:
        cam_shake_time = max(0.0, cam_shake_time - dt)
        amp = cam_shake_intensity * (cam_shake_time / max(0.01, cam_shake_duration))
        camera.position = Vec3(
            cam_base_pos.x + random.uniform(-amp, amp),
            cam_base_pos.y + random.uniform(-amp, amp),
            cam_base_z + cam_zoom_delta,
        )
    elif camera.parent == camera_pivot:
        camera.position = Vec3(cam_base_pos.x, cam_base_pos.y, cam_base_z + cam_zoom_delta)

    if nine_lives_immunity > 0:
        nine_lives_immunity = max(0.0, nine_lives_immunity - dt)
        nine_lives_blink_timer -= dt
        if nine_lives_blink_timer <= 0:
            nine_lives_blink_timer = 0.25
            safe_blink(player, color.white, duration=0.12)

    if network_connected:
        if not _entity_alive(remote_player):
            _create_remote_player(network_remote_snapshot.get('char', 'puss') if network_remote_snapshot else 'puss')
        _apply_remote_snapshot(dt)

        if _entity_alive(remote_player) and selected_char == 'death' and _whistle_remaining > 0:
            rp_diff = remote_player.position - player.position
            rp_diff.y = 0
            rp_dist = rp_diff.length()
            if rp_dist < WHISTLE_TERROR_RADIUS and rp_dist > 0.01:
                inner_zone = WHISTLE_TERROR_RADIUS * 0.60
                if rp_dist <= inner_zone:
                    flee_dir_r = rp_diff.normalized()
                    panic_mult_r = lerp(1.65, 2.3, 1.0 - (rp_dist / max(0.001, inner_zone)))
                    next_rp = remote_player.position + flee_dir_r * 5.6 * panic_mult_r * dt
                    next_rp.x = clamp(next_rp.x, -PLATFORM_HALF + 1.5, PLATFORM_HALF - 1.5)
                    next_rp.z = clamp(next_rp.z, -PLATFORM_HALF + 1.5, PLATFORM_HALF - 1.5)
                    remote_player.position = next_rp
                    if remote_fear_label:
                        remote_fear_label.text = "FEAR!"
                        remote_fear_label.visible = True
                elif remote_fear_label:
                    remote_fear_label.text = "..."
                    remote_fear_label.visible = True
            elif remote_fear_label:
                remote_fear_label.visible = False
        elif remote_fear_label:
            remote_fear_label.visible = False

    if easter_egg_active:
        update_easter_egg_map()
        if easter_egg_mouse_unlocked and easter_egg_cursor:
            easter_egg_cursor.position = (mouse.position[0], mouse.position[1], -0.08)

    if dash_cooldown > 0:
        dash_cooldown = max(0.0, dash_cooldown - dt)
        if hud_dash_text:
            hud_dash_text.text = f"DASH [{_format_control_binding(controls['dash'])}]: {dash_cooldown:.1f}s"
            hud_dash_text.color = color.gray
    else:
        if hud_dash_text:
            hud_dash_text.text = f"DASH [{_format_control_binding(controls['dash'])}]: Ready"
            hud_dash_text.color = color.cyan

    if not (easter_egg_active and easter_egg_mouse_unlocked):
        if mouse.velocity[0] != 0 or mouse.velocity[1] != 0:
            camera_yaw   += mouse.velocity[0] * mouse_sensitivity
            camera_pitch -= mouse.velocity[1] * mouse_sensitivity
            camera_pitch  = clamp(camera_pitch, -28.0, 58.0)

    move_vec = Vec3(0, 0, 0)
    if not is_blocking and player_charmed_timer <= 0:
        if held_keys[controls['forward']]:  move_vec.z += 1
        if held_keys[controls['backward']]: move_vec.z -= 1
        if held_keys[controls['left']]:     move_vec.x -= 1
        if held_keys[controls['right']]:    move_vec.x += 1

    is_moving = move_vec.length() > 0.01
    is_sprint = is_moving and bool(held_keys[controls['sprint']])

    if is_moving:
        move_vec = move_vec.normalized()
        yaw_rad = math.radians(camera_yaw)
        cam_fwd   = Vec3(math.sin(yaw_rad), 0, math.cos(yaw_rad))
        cam_right = Vec3(math.cos(yaw_rad), 0, -math.sin(yaw_rad))
        world_dir = (cam_fwd * move_vec.z + cam_right * move_vec.x).normalized()

        speed = BASE_SPEED * (SPRINT_MULT if is_sprint else 1.0)
        if 'speed' in match_cheats:
            speed *= 1.3
        player.position += world_dir * speed * dt

        target_yaw = math.degrees(math.atan2(world_dir.x, world_dir.z))
        diff_yaw = (target_yaw - player.rotation_y + 180) % 360 - 180
        player.rotation_y += diff_yaw * min(1.0, 16.0 * dt)

        anim_speed = 22.0 if is_sprint else 13.0
        swing_amp  = 36.0 if is_sprint else 22.0
        walk_time += dt * anim_speed

        if selected_char == 'perrito':
            if leg_left:   leg_left.rotation_x   = math.sin(walk_time) * swing_amp
            if leg_back_r: leg_back_r.rotation_x = math.sin(walk_time) * swing_amp
            if leg_right:  leg_right.rotation_x  = -math.sin(walk_time) * swing_amp
            if leg_back_l: leg_back_l.rotation_x = -math.sin(walk_time) * swing_amp
            if tail_entity: tail_entity.rotation_y = math.sin(walk_time * 2.2) * 35.0
        else:
            if leg_left:  leg_left.rotation_x  = math.sin(walk_time) * swing_amp
            if leg_right: leg_right.rotation_x = -math.sin(walk_time) * swing_amp
            if not is_attacking and not is_blocking:
                if arm_left:   arm_left.rotation_x   = math.sin(walk_time) * 14.0
                if weapon_arm: weapon_arm.rotation_x = -math.sin(walk_time) * 14.0
    else:
        if leg_left:   leg_left.rotation_x   = lerp(leg_left.rotation_x, 0, dt * 10)
        if leg_right:  leg_right.rotation_x  = lerp(leg_right.rotation_x, 0, dt * 10)
        if leg_back_l: leg_back_l.rotation_x = lerp(leg_back_l.rotation_x, 0, dt * 10)
        if leg_back_r: leg_back_r.rotation_x = lerp(leg_back_r.rotation_x, 0, dt * 10)
        if not is_attacking and not is_blocking:
            if arm_left:   arm_left.rotation   = Vec3(0, 0, 0)
            if weapon_arm: weapon_arm.rotation = Vec3(0, 0, 0)

    on_platform = (abs(player.x) <= PLATFORM_HALF and abs(player.z) <= PLATFORM_HALF)

    if not is_grounded or not on_platform:
        y_velocity -= GRAVITY * dt
        player.y += y_velocity * dt
        if on_platform and player.y <= 0.0 and y_velocity <= 0.0:
            player.y = 0.0
            y_velocity = 0.0
            is_grounded = True
        else:
            is_grounded = False
    else:
        player.y = 0.0
        y_velocity = 0.0
        is_grounded = True

    if player.y < -25.0:
        if game_mode == 'multiplayer':
            player_hp = 0.0
            update_hud()
            trigger_game_over(victory=False)
        else:
            respawn_player()

    if _entity_alive(camera_pivot):
        camera_pivot.position = player.position + Vec3(0, current_pivot_height, 0)
        camera_pivot.rotation_y = camera_yaw
        camera_pivot.rotation_x = camera_pitch

    resolve_collisions()

    for bot in list(active_bots):
        if _bot_alive(bot):
            bot.update_ai(dt, player.position)

    active_bots[:] = [b for b in active_bots if _bot_alive(b)]

    if game_mode == 'pve':
        living = len(active_bots)
        if living < MAX_BOTS:
            bot_respawn_timer += dt
            if bot_respawn_timer >= 2.5:
                bot_respawn_timer = 0.0
                spawn_bot()
        else:
            bot_respawn_timer = 0.0

    if network_role:
        with network_snapshot_lock:
            network_local_snapshot.update({
                'match_id': match_id,
                'x': float(player.x),
                'y': float(player.y),
                'z': float(player.z),
                'yaw': float(player.rotation_y),
                'attack_seq': int(network_attack_sequence),
                'attack_step': int(network_attack_step),
                'ult_seq': int(network_ult_sequence),
                'ult_active': bool(_ring_of_fire_active),
                'ult_cx': float(_ring_of_fire_center.x),
                'ult_cz': float(_ring_of_fire_center.z),
                'ult_yaw': float(_ring_of_fire_yaw),
                'cute_eyes_seq': int(network_cute_eyes_seq),
                'invis': bool(selected_char == 'kitty' and shadow_remaining > 0),
                'gatita_active': bool(selected_char == 'puss' and gatita_remaining > 0),
                'therapy_active': bool(selected_char == 'perrito' and therapy_remaining > 0),
                'char': str(selected_char),
                'moving': bool(is_moving),
                'sprinting': bool(is_sprint),
                'blocking': bool(is_blocking),
                'hp': float(player_hp),
                'ko': bool(player_hp <= 0),
                'state': str(game_state),
                'last_hit': network_last_hit,
            })


# =============================================================================
# LAUNCH
# =============================================================================
show_main_menu()
app.run()