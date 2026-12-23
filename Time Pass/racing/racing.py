import socket
import threading
import json
import os
import time
import math

# ==============================================================================
# --- 1. INTERNAL SERVER LOGIC (Runs inside a background thread if hosting) ---
# ==============================================================================
srv_game_state = {"players": {}, "blocks": [], "driving_vehicles": {}}
srv_clients = []
srv_lock = threading.Lock()

def srv_broadcast(message, exclude_conn=None):
    data = json.dumps(message).encode('utf-8') + b'\n'
    to_remove = []
    with srv_lock:
        for client in srv_clients:
            if client != exclude_conn:
                try:
                    client.sendall(data)
                except:
                    to_remove.append(client)
        for client in to_remove:
            if client in srv_clients:
                srv_clients.remove(client)

def srv_handle_client(conn, addr):
    client_id = f"{addr[0]}:{addr[1]}"
    with srv_lock:
        srv_clients.append(conn)
        conn.sendall(json.dumps({
            "type": "init", 
            "id": client_id, 
            "blocks": srv_game_state["blocks"],
            "driving_vehicles": srv_game_state["driving_vehicles"]
        }).encode('utf-8') + b'\n')

    buffer = ""
    try:
        while True:
            data = conn.recv(4096).decode('utf-8')
            if not data: break
            buffer += data
            while '\n' in buffer:
                line, buffer = buffer.split('\n', 1)
                if not line: continue
                msg = json.loads(line)
                
                if msg["type"] == "move":
                    with srv_lock: srv_game_state["players"][client_id] = msg["data"]
                    srv_broadcast({"type": "sync_players", "players": srv_game_state["players"]}, exclude_conn=conn)
                elif msg["type"] == "place":
                    with srv_lock: srv_game_state["blocks"].append(msg["data"])
                    srv_broadcast({"type": "place", "data": msg["data"]}, exclude_conn=conn)
                elif msg["type"] == "break":
                    pos_to_remove = msg["data"]["pos"]
                    with srv_lock: srv_game_state["blocks"] = [b for b in srv_game_state["blocks"] if b["pos"] != pos_to_remove]
                    srv_broadcast({"type": "break", "data": msg["data"]}, exclude_conn=conn)
                elif msg["type"] == "drive_start":
                    with srv_lock: srv_game_state["driving_vehicles"][client_id] = msg["data"]["blocks"]
                    srv_broadcast({"type": "drive_start", "id": client_id, "blocks": msg["data"]["blocks"]}, exclude_conn=conn)
                elif msg["type"] == "drive_stop":
                    with srv_lock:
                        if client_id in srv_game_state["driving_vehicles"]:
                            del srv_game_state["driving_vehicles"][client_id]
                    srv_broadcast({"type": "drive_stop", "id": client_id}, exclude_conn=conn)
    except:
        pass
    finally:
        with srv_lock:
            if conn in srv_clients: srv_clients.remove(conn)
            if client_id in srv_game_state["players"]: del srv_game_state["players"][client_id]
            if client_id in srv_game_state["driving_vehicles"]: del srv_game_state["driving_vehicles"][client_id]
        conn.close()
        srv_broadcast({"type": "player_left", "id": client_id})

def launch_internal_server():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        server.bind(('0.0.0.0', 5555))
        server.listen()
        while True:
            conn, addr = server.accept()
            threading.Thread(target=srv_handle_client, args=(conn, addr), daemon=True).start()
    except Exception as e:
        print(f"[SERVER ERROR] Could not start background server: {e}")

# ==============================================================================
# --- 2. MULTI-STAGE TERMINAL STARTUP MENU ---
# ==============================================================================
print("\n" + "="*40)
print("     PHOENIX VEHICLE BUILDER & RACER     ")
print("="*40)
print("[1] Singleplayer (Offline Mode)")
print("[2] Multiplayer (LAN Setup)")
choice = input("\nSelect game mode (1 or 2): ").strip()

is_multiplayer = False
is_hosting = False
username = "LocalDriver"
SERVER_IP = '192.168.0.191'
PORT = 5555
unlimited_parts = False

if choice.lower() == 'haha':
    unlimited_parts = True
elif choice == '2' or choice == '676767':
    is_multiplayer = True
    if choice == '676767':
        unlimited_parts = True
        print("\n[CHEAT CODE] Unlimited Parts Multiplayer Activated! 676767!")
    print("\n" + "-"*30)
    print("       MULTIPLAYER OPTIONS")
    print("-"*30)
    print("[1] Host a Server")
    print("[2] Join a Server")
    mp_choice = input("\nSelect option (1 or 2): ").strip()
    
    username = input("Enter your username: ").strip() or "Player"
    
    if mp_choice == '1':
        is_hosting = True
        SERVER_IP = '127.0.0.1'  # Host loops back to their own internal server thread
        print("\n[HOST] Launching background game server engine...")
        threading.Thread(target=launch_internal_server, daemon=True).start()
        time.sleep(0.5)  # Let server bind cleanly before connecting
    else:
        ip_input = input("Enter Host IP Address (Leave blank for Localhost): ").strip()
        if ip_input:
            SERVER_IP = ip_input
        print(f"\n[CLIENT] Attempting connection to remote terminal at {SERVER_IP}...")
else:
    if unlimited_parts:
        print("\n[EASTER EGG] Unlimited Parts Singleplayer Activated! Haha!")
    else:
        print("\n[LAUNCHING] Starting Offline Singleplayer Sandbox...")

# ==============================================================================
# --- 3. GAME ENGINE INITIALIZATION ---
# ==============================================================================
from ursina import *
from ursina.prefabs.first_person_controller import FirstPersonController

app = Ursina()
application.development_mode = False

# Set window icon from logo.png
try:
    import os
    logo_path = os.path.join('racng', 'logo.png')
    if os.path.exists(logo_path):
        window.icon = logo_path
except:
    pass  # Skip if not available 

# --- Ambient Background Music ---
bg_music = Audio('calm.mp3', loop=True, autoplay=True, volume=0.3) 

# --- Network Tracking Tables ---
client_socket = None
my_id = username
remote_players = {}  
remote_blocks = {}   
remote_vehicles = {}  # Track parented blocks for remote driving players
remote_nametags = {}  # Floating username Text above each remote player
net_queue = []       
queue_lock = threading.Lock()
save_plates = []
load_plates = []
rotating_symbols = []
player_last_on_save = False
player_last_on_load = False
gp_lt_place_latched = False
gp_rt_break_latched = False

# --- Physics Constants ---
selected_block_type = 1
is_driving = False
current_speed = 0.0
max_speed = 0.0
acceleration = 0.0
mouse_accelerate = False
mouse_brake = False
deceleration = 0.0
vehicle_y_velocity = 0.0  
lowest_y_offset = 0.0     
car_weight = 0
base_engine_power = 120 
car_parts = []
car_velocity = Vec3(0, 0, 0) 
max_fuel = 0.0
current_fuel = 0.0
fuel_timer = 0.0
is_drifting = False
skid_timer = 0.0

# --- Race / Lap variables
current_lap = 1
total_laps = 3
checkpoints_hit = []
lap_start_time = 0
best_lap_time = None
current_lap_time = 0
race_finished = False
race_countdown = -1.0
checkpoint_entities = []
checkpoint_hit_times = {}  # Track when each checkpoint was hit
checkpoints_rendered = set()  # Track which checkpoints are visible
next_checkpoint_to_render = 3  # Next checkpoint index to display

# --- Shop / Currency variables
player_money = 500
shop_ui_open = False
shop_ui_elements = []


PART_DATA = {
    1: {'name': 'Base Block', 'color': color.white, 'weight': 5, 'inventory': 10, 'model': 'cube', 'scale': (1, 1, 1), 'offset': (0, 0, 0), 'rot': (0, 0, 0)},
    2: {'name': 'Wheel', 'color': color.white, 'weight': 4, 'inventory': 4, 'model': 'racing_tire.obj', 'scale': (0.97, 0.97, 0.97), 'offset': (0, 0, 0), 'rot': (0, 0, 0)},
    3: {'name': 'Suspension', 'color': color.white, 'weight': 3, 'inventory': 4, 'model': 'suspension.obj', 'scale': (1.35, 1.35, 0.99), 'offset': (-0.028, -0.027, 0), 'rot': (0, 0, 0)},
    4: {'name': 'Engine', 'color': color.white, 'weight': 15, 'inventory': 1, 'model': 'v8_engine.obj', 'scale': (0.43, 0.43, 0.43), 'offset': (0, -0.35, -0.029), 'rot': (0, 0, 0)},
    5: {'name': 'Driver Seat', 'color': color.white, 'weight': 4, 'inventory': 1, 'model': 'driver_seat.obj', 'scale': (1, 1, 1), 'offset': (0, -0.452, -0.035), 'rot': (0, 0, 0)},
    6: {'name': 'Fuel Tank', 'color': color.white, 'weight': 10, 'inventory': 2, 'model': 'fuel_tank.obj', 'scale': (0.745, 0.745, 0.745), 'offset': (0, -0.297, 0), 'rot': (0, 0, 0)},
    7: {'name': 'Thruster', 'color': color.white, 'weight': 6, 'inventory': 0, 'model': 'thruster.obj', 'scale': (1, 1, 1), 'offset': (0, 0, -0.01), 'rot': (0, 0, 0)},
    8: {'name': 'Scaffolding', 'color': color.gray, 'weight': 0.1, 'inventory': 50, 'model': 'cube', 'scale': (1, 1, 1), 'offset': (0, 0, 0), 'rot': (0, 0, 0)},
    9: {'name': 'Wing', 'color': color.white, 'weight': 2, 'inventory': 4, 'model': 'wing_end.obj', 'scale': (0.757, 1, 0.717), 'offset': (-0.5, -0.02, -0.321), 'rot': (0, 0, 0)},
    10: {'name': 'Wing Mid', 'color': color.white, 'weight': 2, 'inventory': 0, 'model': 'wing_middle.obj', 'scale': (1, 1, 0.717), 'offset': (-0.5, -0.02, -0.464), 'rot': (0, 0, 0)}
}

garage_centers = [
    Vec3(-50, 0, -60), Vec3(-50, 0, 0), Vec3(-50, 0, 60),
    Vec3(80, 0, -60),  Vec3(80, 0, 0),  Vec3(80, 0, 60)
]

# Environment Architecture
ground = Entity(model='plane', scale=(200, 1, 200), color=color.dark_gray, collider='box')
track = Entity(model='cube', scale=(20, 0.1, 150), position=(20, 0.01, 0), color=color.black, collider='box')
for center in garage_centers:
    Entity(model='cube', scale=(30, 0.11, 30), position=(center.x, 0.015, center.z), color=color.blue, collider='box')
    # --- Save Pressure Plate (green) ---
    _sp = Entity(model='cube', scale=(3, 0.08, 3), position=(center.x - 12, 0.04, center.z - 12), color=color.green)
    save_plates.append(_sp)
    _sp_sym = Entity(model='cube', scale=(0.5, 0.5, 0.5), position=(center.x - 12, 1.2, center.z - 12), color=color.green)
    rotating_symbols.append(_sp_sym)
    # --- Load Pressure Plate (yellow/gold) ---
    _lp = Entity(model='cube', scale=(3, 0.08, 3), position=(center.x + 12, 0.04, center.z - 12), color=color.yellow)
    load_plates.append(_lp)
    _lp_sym = Entity(model='cube', scale=(0.5, 0.5, 0.5), position=(center.x + 12, 1.2, center.z - 12), color=color.yellow)
    rotating_symbols.append(_lp_sym)

# Bridge to new area
bridge = Entity(model='cube', scale=(20, 0.1, 200), position=(20, 0.01, 160), color=color.gray, collider='box')

# Add image to garage wall (garage 0, left side)
try:
    import os
    image_path = os.path.join(os.path.dirname(__file__), 'image.png')
    garage_wall = Entity(model='cube', scale=(5, 8, 30), position=(garage_centers[0].x - 17.5, 4, garage_centers[0].z), 
                         color=color.white, collider=None, texture=image_path)
except Exception as e:
    print(f"Could not load image texture: {e}")

# Oval race track (very big) - positioned far away
oval_track_center = Vec3(20, 0.01, 380)
oval_scale_x = 150  # Major axis
oval_scale_z = 80   # Minor axis
oval_track_outer = Entity(model='cube', scale=(oval_scale_x * 2, 0.1, oval_scale_z * 2), position=oval_track_center, color=color.black, collider='box')
oval_track_inner = Entity(model='cube', scale=(oval_scale_x * 1.6, 0.08, oval_scale_z * 1.6), position=(oval_track_center.x, 0.05, oval_track_center.z), color=color.dark_gray, collider='box')

# Extended ground plane for race track area
race_ground = Entity(model='plane', scale=(400, 1, 300), position=(20, -0.5, 380), color=color.dark_gray, collider='box')

sky = Sky(color=color.rgb(135/255, 206/255, 250/255))

player = FirstPersonController(position=(-50, 2, -10))

# --- Additional structures: mirrored bridge, long test road, U-turn and return road
# Mirror of the existing bridge on the other side of the map (removed)

# Long straight road to test top speeds
long_road_length = 1500
long_road_start_z = oval_track_center.z + oval_scale_z * 2 + 20
long_road = Entity(model='cube', scale=(20, 0.1, long_road_length), position=(oval_track_center.x, 0.01, long_road_start_z + long_road_length / 2), color=color.black, collider='box')

# U-turn pad at the end of the long road and a return parallel road
u_turn_pad = Entity(model='cube', scale=(60, 0.1, 60), position=(oval_track_center.x, 0.01, long_road_start_z + long_road_length + 30), color=color.gray, collider='box')
return_road = Entity(model='cube', scale=(20, 0.1, long_road_length), position=(oval_track_center.x, 0.01, long_road_start_z + long_road_length + 60 + long_road_length / 2), color=color.black, collider='box')

# --- New bridge + winding hairpin test road (for brakes and drifting)
# Bridge leading to the hairpin zone
# Bridge leading to the hairpin zone — place it adjacent to the main bridge so it's reachable
hairpin_bridge_x = bridge.x + 120
hairpin_bridge_z = bridge.z + (bridge.scale_z / 2) + 10
hairpin_bridge = Entity(model='cube', scale=(30, 0.2, 30), position=(hairpin_bridge_x, 0.01, hairpin_bridge_z), color=color.brown, collider='box')

# Create a sequence of hairpin segments that zig-zag back and forth
hairpin_segments = []
# Make segments longer and use alternating lateral offsets so pieces connect
seg_len = 60
seg_width = 20
num_hairpins = 12
lateral_base = 14
lateral_step = 2
start_x = hairpin_bridge.x + 20
start_z = hairpin_bridge.z + 20
hairpin_segment_entities = []
for i in range(num_hairpins):
    side = -1 if i % 2 == 0 else 1
    lateral = side * (lateral_base + (i // 2) * lateral_step)
    seg_x = start_x + lateral
    # place each segment so its end slightly overlaps the previous segment
    seg_z = start_z + i * (seg_len - 8)
    # compute yaw so the segment points toward the next lateral offset (makes a true zig-zag)
    next_side = -1 if (i+1) % 2 == 0 else 1
    next_lateral = next_side * (lateral_base + ((i+1) // 2) * lateral_step)
    dx = (start_x + next_lateral) - seg_x
    dz = (seg_len - 8)
    yaw = math.degrees(math.atan2(dx, dz))
    seg = Entity(model='cube', scale=(seg_width, 0.12, seg_len), position=(seg_x, 0.01, seg_z), rotation=(0, yaw, 0), color=color.black, collider='box')
    hairpin_segments.append(seg)
    # Add a small connector pad parented to the segment so it follows the rotation
    pad = Entity(parent=seg, model='cube', scale=(seg_width + 6, 0.12, 8), position=(0, 0.01, seg_len/2 - 4), color=color.gray, collider='box')
    hairpin_segments.append(pad)
    hairpin_segment_entities.append(seg)

# Create connectors between consecutive segments to make a continuous road
for idx in range(len(hairpin_segment_entities) - 1):
    a = hairpin_segment_entities[idx]
    b = hairpin_segment_entities[idx + 1]
    # compute forward vectors from rotation_y (Ursina uses rotation_y in degrees)
    rad_a = math.radians(a.rotation_y)
    rad_b = math.radians(b.rotation_y)
    forward_a = Vec3(math.sin(rad_a), 0, math.cos(rad_a))
    forward_b = Vec3(math.sin(rad_b), 0, math.cos(rad_b))
    # end point of a and start point of b (approx)
    end_a = a.position + forward_a * (seg_len / 2)
    start_b = b.position - forward_b * (seg_len / 2)
    mid = (end_a + start_b) / 2
    dist = distance(end_a, start_b)
    if dist < 0.1:
        continue
    # connector oriented from a to b
    conn_yaw = math.degrees(math.atan2((start_b.x - end_a.x), (start_b.z - end_a.z)))
    connector = Entity(model='cube', scale=(seg_width, 0.12, dist + 2), position=(mid.x, 0.01, mid.z), rotation=(0, conn_yaw, 0), color=color.black, collider='box')
    hairpin_segments.append(connector)

# A larger U-turn pad at the end of the hairpins and a small return connector
hairpin_u_turn = Entity(model='cube', scale=(80, 0.2, 80), position=(start_x, 0.01, start_z + num_hairpins * (seg_len - 8) + 40), color=color.gray, collider='box')
hairpin_return = Entity(model='cube', scale=(20, 0.1, 300), position=(start_x + 140, 0.01, hairpin_u_turn.z + 160), color=color.black, collider='box')

# ==============================================================================
# --- RACE PORTAL (standing arch) ---
# ==============================================================================
# Place the portal in front of the right-hand garage cluster
portal_pos = Vec3(garage_centers[3].x + 20, 0, garage_centers[3].z)

# Left pillar
_pl = Entity(model='cube', scale=(1.2, 8, 1.2),
             position=(portal_pos.x, 4, portal_pos.z - 3.5),
             color=color.magenta, collider=None)
# Right pillar
_pr = Entity(model='cube', scale=(1.2, 8, 1.2),
             position=(portal_pos.x, 4, portal_pos.z + 3.5),
             color=color.magenta, collider=None)
# Top crossbar
_pt = Entity(model='cube', scale=(1.2, 1.2, 9),
             position=(portal_pos.x, 8.6, portal_pos.z),
             color=color.magenta, collider=None)
# Glowing fill (semi-transparent, pulsates)
portal_fill = Entity(model='cube', scale=(0.3, 7, 7),
                     position=(portal_pos.x, 4.3, portal_pos.z),
                     color=color.rgba(180, 0, 255, 160), collider=None)
# Sign board above arch
_psign = Entity(model='cube', scale=(0.25, 2.0, 8),
                position=(portal_pos.x - 0.5, 10.5, portal_pos.z),
                color=color.black, collider=None)
# 3D billboard text -- look_at(camera) each frame makes it face the player
portal_label = Text(
    text='ENTER RACE',
    parent=scene,
    position=Vec3(portal_pos.x - 0.4, 10.5, portal_pos.z),
    scale=20,
    color=color.cyan,
    origin=(0, 0)
)

# --- Race arena at z=1200 ---
race_center = Vec3(20, 0, 1200)
# Large flat ground for the race area
Entity(model='cube', scale=(400, 0.15, 600),
       position=(race_center.x, -0.08, race_center.z),
       color=color.dark_gray, collider='box')
# Outer oval track surface
Entity(model='cube', scale=(220, 0.12, 320),
       position=(race_center.x, 0, race_center.z),
       color=color.black, collider='box')
# Inner infield (grass-like)
Entity(model='cube', scale=(160, 0.1, 230),
       position=(race_center.x, 0.01, race_center.z),
       color=color.dark_gray, collider='box')
# Start/finish line
start_line = Entity(model='cube', scale=(60, 0.13, 4),
    position=(race_center.x, 0.02, race_center.z - 110),
    rotation=(0, 90, 0),
    color=color.white, collider='box')
# Barrier walls around the outside
Entity(model='cube', scale=(225, 2, 4), position=(race_center.x, 1, race_center.z - 163), color=color.red, collider='box')
Entity(model='cube', scale=(225, 2, 4), position=(race_center.x, 1, race_center.z + 163), color=color.red, collider='box')
Entity(model='cube', scale=(4, 2, 328), position=(race_center.x - 113, 1, race_center.z), color=color.red, collider='box')
Entity(model='cube', scale=(4, 2, 328), position=(race_center.x + 113, 1, race_center.z), color=color.red, collider='box')

# Return portal on the side of the race arena (cyan arch)
return_portal_pos = Vec3(race_center.x + 120, 0, race_center.z)
_rpl = Entity(model='cube', scale=(1.2, 8, 1.2), position=(return_portal_pos.x, 4, return_portal_pos.z - 3.5), color=color.cyan, collider=None)
_rpr = Entity(model='cube', scale=(1.2, 8, 1.2), position=(return_portal_pos.x, 4, return_portal_pos.z + 3.5), color=color.cyan, collider=None)
_rpt = Entity(model='cube', scale=(1.2, 1.2, 9),  position=(return_portal_pos.x, 8.6, return_portal_pos.z), color=color.cyan, collider=None)
return_fill = Entity(model='cube', scale=(0.3, 7, 7), position=(return_portal_pos.x - 0.8, 4.3, return_portal_pos.z), color=color.rgba(0, 220, 255, 160), collider=None)
# Sign board above return arch
_rsign = Entity(model='cube', scale=(0.25, 2.0, 7),
                position=(return_portal_pos.x - 0.5, 10.5, return_portal_pos.z),
                color=color.black, collider=None)
# 3D billboard text -- look_at(camera) each frame makes it face the player
_return_label = Text(
    text='EXIT RACE',
    parent=scene,
    position=Vec3(return_portal_pos.x - 0.4, 10.5, return_portal_pos.z),
    scale=20,
    color=color.magenta,
    origin=(0, 0)
)

# Teleport cooldown
portal_cooldown = 2.0
_last_portal_time = -999.0

# --- Checkpoints for lap system (placed around oval)
checkpoint_count = 10
_outer_rx = 220 / 2
_outer_rz = 320 / 2
_inner_rx = 160 / 2
_inner_rz = 230 / 2
_rx = (_outer_rx + _inner_rx) / 2
_rz = (_outer_rz + _inner_rz) / 2
for i in range(checkpoint_count):
    ang = math.radians(i * (360 / checkpoint_count) - 110)
    cx = race_center.x + math.cos(ang) * _rx
    cz = race_center.z + math.sin(ang) * _rz
    cp = Entity(model='cube', scale=(18, 0.2, 8), position=(cx, 0.02, cz), color=color.yellow, collider='box')
    cp.checkpoint_index = i
    cp_text = Text(parent=cp, text=str(i+1), world_scale=2, position=(0, 1.2), color=color.black, origin=(0,0))
    # Only make first 3 visible initially
    if i < 3:
        cp.enabled = True
        checkpoints_rendered.add(i)
    else:
        cp.enabled = False
    checkpoint_entities.append(cp)

# UI for laps and times
lap_text = Text(text='', position=(-0.6, 0.42), scale=1.4, color=color.white)
lap_time_text = Text(text='', position=(-0.6, 0.38), scale=1.1, color=color.orange)
best_lap_text = Text(text='', position=(-0.6, 0.34), scale=1.0, color=color.yellow)
race_status_text = Text(text='', position=(0, 0.2), scale=2, color=color.green, origin=(0,0))
countdown_text = Text(text='', position=(0, 0.15), scale=6, color=color.yellow, origin=(0,0))

# Display UI Surfaces
hotbar_text = Text(text="Loading...", position=(-0.85, 0.45), scale=1.2, color=color.yellow, background=True)
warning_text = Text(text="", position=(0, 0.2), scale=2, color=color.red, origin=(0,0))
fuel_text = Text(text="", position=(0, -0.32), scale=2, color=color.orange, origin=(0,0))
speedometer = Text(text="", position=(0, -0.4), scale=2, color=color.yellow, origin=(0,0))

speedo_min_angle = -120
speedo_max_angle = 120
speedo_radius = 0.14

speedo_bg = Entity(
    parent=camera.ui,
    model=Circle(resolution=32),
    scale=speedo_radius * 2,
    position=(0.68, -0.35),
    color=color.gray,
    enabled=False
)

# Unnumbered dot divisions from 0% (left) to 100% (right)
speedo_dots = []
dot_count = 9
for i in range(dot_count):
    t = i / (dot_count - 1)
    angle_deg = lerp(speedo_min_angle, speedo_max_angle, t)
    angle_rad = math.radians(angle_deg + 90)
    dot_r = speedo_radius * 3
    is_major = (i % 2 == 0)
    is_redline = (i >= dot_count - 2)
    dot = Entity(
        parent=speedo_bg,
        model=Circle(resolution=12),
        scale=0.045 if is_major else 0.025,
        position=(math.cos(angle_rad) * dot_r, math.sin(angle_rad) * dot_r, -0.01),
        color=color.red if is_redline else color.white
    )
    speedo_dots.append(dot)

# Pivot centered on the dial so the needle sweeps cleanly across the dots
speedo_needle_pivot = Entity(
    parent=speedo_bg,
    rotation_z=speedo_min_angle,
    z=-0.02
)
speedo_needle = Entity(
    parent=speedo_needle_pivot,
    model='quad',
    scale=(0.025, 0.38),
    y=0.17,
    color=color.orange
)
speedo_center_pin = Entity(
    parent=speedo_bg,
    model=Circle(resolution=16),
    scale=0.09,
    z=-0.03,
    color=color.light_gray
)

def toggle_shop():
    global shop_ui_open
    if not is_driving:
        shop_ui_open = not shop_ui_open
        if shop_ui_open:
            open_shop()
        else:
            close_shop()

def open_shop():
    global player_money, shop_ui_open, shop_ui_elements
    shop_ui_open = True
    for elem in shop_ui_elements:
        destroy(elem)
    shop_ui_elements.clear()
    
    # Create shop background
    bg = Panel(size=(0.6, 0.8), position=(0, 0))
    shop_ui_elements.append(bg)
    
    # Title
    title = Text(text='SHOP', parent=bg, position=(0, 0.35), scale=1.5, color=color.yellow)
    shop_ui_elements.append(title)
    
    # Money display
    money_text = Text(text=f'MONEY: ${player_money}', parent=bg, position=(0, 0.25), scale=1, color=color.white)
    money_text.name = 'money_display'
    shop_ui_elements.append(money_text)
    
    # Purchase buttons
    y_pos = 0.12
    items = [('Fuel Tank', 100, 6, 2), ('Engine', 200, 4, 1), ('Thruster', 1500, 7, 1)]
    
    for item_name, price, part_id, qty in items:
        def make_purchase(item_name=item_name, price=price, part_id=part_id, qty=qty):
            global player_money
            if player_money >= price:
                player_money -= price
                PART_DATA[part_id]['inventory'] += qty
                for e in shop_ui_elements:
                    if isinstance(e, Text) and hasattr(e, 'name') and e.name == 'money_display':
                        e.text = f'MONEY: ${player_money}'
                update_hotbar_ui()
        
        btn = Button(text=f'{item_name} (${price})', parent=bg, position=(0, y_pos), scale=0.1,
                    color=color.green, highlight_color=color.lime, pressed_color=color.white,
                    text_color=color.black, on_click=make_purchase)
        shop_ui_elements.append(btn)
        y_pos -= 0.12
    
    # Close button
    close_btn = Button(text='CLOSE', parent=bg, position=(0, -0.35), scale=0.04,
                      color=color.red, highlight_color=color.orange, pressed_color=color.white,
                      text_color=color.black, on_click=close_shop)
    shop_ui_elements.append(close_btn)

def close_shop():
    global shop_ui_open, shop_ui_elements
    shop_ui_open = False
    for e in shop_ui_elements:
        destroy(e)
    shop_ui_elements.clear()

shop = Button(text="SHOP", position=(-0.85, -0.45), scale=0.05, color=color.yellow, highlight_color=color.orange, pressed_color=color.white, text_color=color.black, on_click=toggle_shop)

# update_shop function removed as it is a performance bottleneck to poll update_hotbar_ui every frame




def update_hotbar_ui():
    if is_multiplayer:
        role = "[HOST]" if is_hosting else "[CLIENT]"
        display_name = f"{username} {role} (ID: {my_id})"
    else:
        display_name = f"{username} [OFFLINE]"
        
    if unlimited_parts:
        display_name += " [UNLIMITED PARTS]"
        
    ui_string = f"PLAYER: {display_name}\nHOTBAR:\n"
    for key, data in PART_DATA.items():
        if key == 10:
            continue
        if key == 7 and not unlimited_parts:
            continue
        prefix = "> " if key == selected_block_type else "  "
        count_str = "∞" if unlimited_parts else str(data['inventory'])
        ui_string += f"{prefix}[{key}] {data['name']} (x{count_str})\n"
    hotbar_text.text = ui_string

def in_build_zone(pos):
    for center in garage_centers:
        if abs(pos.x - center.x) <= 15 and abs(pos.z - center.z) <= 15:
            return True
    return False

def get_nearest_garage(pos):
    nearest = garage_centers[0]
    min_dist = distance(pos, nearest)
    for g in garage_centers[1:]:
        d = distance(pos, g)
        if d < min_dist: min_dist = d; nearest = g
    return nearest

vehicle_parent = Entity(position=(0,0,0))

hologram = Entity(collider=None, add_to_scene_entities=False)
hologram_visual = Entity(parent=hologram, model='cube', color=color.white, alpha=0.5, collider=None, texture='white_cube', add_to_scene_entities=False)

def send_net_msg(msg_type, data):
    if is_multiplayer and client_socket:
        try:
            packet = json.dumps({"type": msg_type, "data": data}).encode('utf-8') + b'\n'
            client_socket.sendall(packet)
        except:
            pass

def receive_loop():
    global my_id
    buffer = ""
    try:
        while True:
            data = client_socket.recv(4096).decode('utf-8')
            if not data: break
            buffer += data
            while '\n' in buffer:
                line, buffer = buffer.split('\n', 1)
                if not line: continue
                msg = json.loads(line)
                with queue_lock:
                    net_queue.append(msg)
    except:
        pass

def connect_to_lan():
    global client_socket, is_multiplayer
    if not is_multiplayer: return
    client_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        client_socket.connect((SERVER_IP, PORT))
        threading.Thread(target=receive_loop, daemon=True).start()
    except Exception as e:
        print(f"Could not reach target network runtime: {e}")
        is_multiplayer = False

def get_build_pos_rot():
    snapped_rot_y = round(player.rotation_y / 90) * 90
    custom_rotation = (0, snapped_rot_y, 0)
    part_height = 0.5  # All vehicle parts occupy a standard 1x1x1 grid cell

    if mouse.hovered_entity:
        target = mouse.hovered_entity
        normal = mouse.normal
        if normal is None:
            return None, custom_rotation, False

        if hasattr(target, 'part_id'):
            h_thickness = target.scale_y if abs(normal.y) > 0.5 else target.scale_x
            build_pos = target.position + normal * ((h_thickness / 2) + part_height)
        else:
            build_pos = mouse.world_point + normal * part_height
    else:
        ray = raycast(camera.world_position, camera.forward, distance=500)
        if not ray.hit:
            return None, custom_rotation, False
        build_pos = ray.world_point + ray.normal * part_height

    build_pos.x = round(build_pos.x)
    build_pos.z = round(build_pos.z)
    build_pos.y = round(build_pos.y)

    is_valid = in_build_zone(build_pos) and distance(build_pos, player.position) > 0.8 and (unlimited_parts or PART_DATA[selected_block_type]['inventory'] > 0)
    return build_pos, custom_rotation, is_valid

def get_wing_extend_dir(part):
    d = Vec3(round(part.right.x), round(part.right.y), round(part.right.z))
    return d if d.length() > 0 else Vec3(1, 0, 0)

def morph_wing_part(part, new_id):
    pos = part.world_position
    data = PART_DATA[new_id]
    part.part_id = new_id
    part.weight = data['weight']
    part.visual.model = data['model']
    part.visual.scale = data['scale']
    part.visual.position = data.get('offset', (0, 0, 0))
    part.visual.color = data['color']
    part.visual.texture = 'white_cube' if data['model'] == 'cube' else None
    pos_list = [round(pos.x, 2), round(pos.y, 2), round(pos.z, 2)]
    rot_list = [part.rotation_x, part.rotation_y, part.rotation_z]
    send_net_msg("break", {"pos": pos_list})
    send_net_msg("place", {"pos": pos_list, "rot": rot_list, "part_id": new_id})

class VehiclePart(Entity):
    def __init__(self, position=(0,0,0), part_id=1, custom_rot=(0,0,0), local_build=True):
        data = PART_DATA[part_id]
        model_name = data['model']
        super().__init__(
            parent=scene, position=position, scale=(1, 1, 1), rotation=custom_rot, origin_y=0
        )
        self.collider = BoxCollider(self, center=Vec3(0, 0, 0), size=Vec3(1, 1, 1))
        self.visual = Entity(
            parent=self,
            model=model_name,
            position=data.get('offset', (0, 0, 0)),
            scale=data['scale'],
            color=data['color'],
            texture='white_cube' if model_name == 'cube' else None,
            collider=None
        )
        self.part_id = part_id
        self.weight = data['weight']
        self.rel_pos = Vec3(0, 0, 0)
        
        if local_build:
            car_parts.append(self)
        else:
            coord_key = (round(position[0],2), round(position[1],2), round(position[2],2))
            remote_blocks[coord_key] = self

def input(key):
    global vehicle_y_velocity
    global selected_block_type, is_driving, mouse_accelerate, mouse_brake

    if key == 'escape':
        mouse.locked = not mouse.locked
        return

    if key.isdigit() and int(key) in PART_DATA:
        val = int(key)
        if val == 10 or (val == 7 and not unlimited_parts):
            return  # Hide Wing Mid and thrusters outside of Unlimited Mode
        selected_block_type = val
        warning_text.text = ""  # Clear any active inventory warning on tool switch
        update_hotbar_ui()

    if key in ('gamepad left shoulder', 'gamepad right shoulder'):
        available_parts = [part_id for part_id in PART_DATA if part_id != 10 and (part_id != 7 or unlimited_parts)]
        if available_parts:
            current_index = available_parts.index(selected_block_type) if selected_block_type in available_parts else 0
            direction = 1 if key == 'gamepad right shoulder' else -1
            selected_block_type = available_parts[(current_index + direction) % len(available_parts)]
            warning_text.text = ""
            update_hotbar_ui()
        
    if is_driving:
        if (key == 'space' or key == 'gamepad y') and vehicle_y_velocity == 0:
            vehicle_y_velocity = 9.0
            vehicle_parent.y += 5
        if key == 'right mouse down':
            mouse_accelerate = True
        if key == 'right mouse up':
            mouse_accelerate = False
        if key == 'left mouse down':
            mouse_brake = True
        if key == 'left mouse up':
            mouse_brake = False
    elif not is_driving:
        if key == 'gamepad y':
            player.jump()
        if key == 'gamepad b':
            target = mouse.hovered_entity
            if target is None:
                target_ray = raycast(camera.world_position, camera.forward, distance=500)
                if target_ray.hit:
                    target = target_ray.entity
            if target is not None and hasattr(target, 'part_id') and target.part_id == 5:
                enter_vehicle(target)
                return

    if not is_driving and mouse.locked:
        if key == 'right mouse down' and mouse.hovered_entity:
            if hasattr(mouse.hovered_entity, 'part_id') and mouse.hovered_entity.part_id == 5:
                enter_vehicle(mouse.hovered_entity)
                return 

        if key == 'gamepad lt place' or (key == 'right mouse down' and mouse.hovered_entity):
            hit = mouse.hovered_entity
            # Smart Wing Chaining: extending an existing Wing End (9) turns it into Wing Mid (10) + spawns new Wing End (9)
            if selected_block_type == 9 and isinstance(hit, VehiclePart) and hit.part_id == 9:
                if not unlimited_parts and PART_DATA[9]['inventory'] <= 0:
                    warning_text.text = f"OUT OF {PART_DATA[9]['name'].upper()}!"
                    return
                extend_dir = get_wing_extend_dir(hit)
                new_end_pos = Vec3(
                    round(hit.x + extend_dir.x, 2),
                    round(hit.y + extend_dir.y, 2),
                    round(hit.z + extend_dir.z, 2)
                )
                if not in_build_zone(new_end_pos):
                    warning_text.text = "CANNOT BUILD OUTSIDE GARAGE!"
                    return
                if not any(distance(p.position, new_end_pos) < 0.1 for p in car_parts):
                    morph_wing_part(hit, 10)
                    VehiclePart(
                        position=new_end_pos,
                        part_id=9,
                        custom_rot=(hit.rotation_x, hit.rotation_y, hit.rotation_z),
                        local_build=True
                    )
                    if not unlimited_parts:
                        PART_DATA[9]['inventory'] -= 1
                    update_hotbar_ui()
                    warning_text.text = ""
                    send_net_msg("place", {
                        "pos": [new_end_pos.x, new_end_pos.y, new_end_pos.z],
                        "rot": [hit.rotation_x, hit.rotation_y, hit.rotation_z],
                        "part_id": 9
                    })
                return

            build_pos, custom_rotation, is_valid = get_build_pos_rot()
            if build_pos:
                if not unlimited_parts and PART_DATA[selected_block_type]['inventory'] <= 0:
                    warning_text.text = f"OUT OF {PART_DATA[selected_block_type]['name'].upper()}!"
                elif not in_build_zone(build_pos):
                    warning_text.text = "CANNOT BUILD OUTSIDE GARAGE!"
                elif is_valid:
                    VehiclePart(position=build_pos, part_id=selected_block_type, custom_rot=custom_rotation, local_build=True)
                    if not unlimited_parts:
                        PART_DATA[selected_block_type]['inventory'] -= 1
                    update_hotbar_ui()
                    warning_text.text = ""  # Clear warning on successful place
                    send_net_msg("place", {"pos": [build_pos.x, build_pos.y, build_pos.z], "rot": list(custom_rotation), "part_id": selected_block_type})
                
        if key in ('left mouse down', 'gamepad rt break'):
            break_target = mouse.hovered_entity
            if key == 'gamepad rt break':
                break_ray = raycast(camera.world_position, camera.forward, distance=500)
                if break_ray.hit:
                    break_target = break_ray.entity
            if isinstance(break_target, VehiclePart) or hasattr(break_target, 'part_id'):
                removed_id = break_target.part_id
                removed_pos = Vec3(break_target.position)
                extend_dir = get_wing_extend_dir(break_target) if removed_id == 9 else None
                coord_key = (round(removed_pos.x, 2), round(removed_pos.y, 2), round(removed_pos.z, 2))
                
                send_net_msg("break", {"pos": [removed_pos.x, removed_pos.y, removed_pos.z]})
                if break_target in car_parts:
                    car_parts.remove(break_target)
                    # Always refund Wing Mid (10) back as Wing End (9)
                    refund_id = 9 if removed_id in (9, 10) else removed_id
                    if not unlimited_parts:
                        PART_DATA[refund_id]['inventory'] += 1
                    destroy(break_target)
                    # Smart Wing Retraction: convert adjacent Wing Mid (10) back into Wing End (9)
                    if removed_id == 9 and extend_dir is not None:
                        prev_pos = removed_pos - extend_dir
                        for p in car_parts:
                            if p.part_id == 10 and distance(p.position, prev_pos) < 0.1:
                                morph_wing_part(p, 9)
                                break
                    update_hotbar_ui()
                    warning_text.text = ""  # Clear any active inventory warning
                else:
                    destroy(break_target)
                if coord_key in remote_blocks: del remote_blocks[coord_key]

    if (key == 'e' or key == 'gamepad b') and is_driving:
        exit_vehicle()
    
    if (key == 'shift' or key == 'gamepad a') and is_driving:
        global is_drifting
        is_drifting = True
    
    if (key == 'shift up' or key == 'gamepad a up') and is_driving:
        is_drifting = False

def enter_vehicle(seat_entity):
    global is_driving, car_weight, max_speed, acceleration, deceleration, current_speed 
    global lowest_y_offset, vehicle_y_velocity, car_velocity, max_fuel, current_fuel
    global mouse_accelerate, mouse_brake
    
    # Check for required parts
    has_engine = any(part.part_id == 4 for part in car_parts)
    has_fuel = any(part.part_id == 6 for part in car_parts)
    has_wheels = sum(1 for part in car_parts if part.part_id == 2) >= 2
    
    if not has_engine:
        warning_text.text = "MISSING ENGINE!"
        return
    if not has_fuel:
        warning_text.text = "MISSING FUEL TANK!"
        return
    if not has_wheels:
        warning_text.text = "MISSING WHEELS!"
        return
    
    warning_text.text = ""
    car_weight = sum(part.weight for part in car_parts)
    num_engines = sum(1 for part in car_parts if part.part_id == 4)
    total_engine_power = base_engine_power * max(1, num_engines)
    max_speed = total_engine_power / (car_weight * 0.05)
    acceleration = total_engine_power / (car_weight * 0.2)
    deceleration = acceleration * 1.5 
    current_speed = 0.0; vehicle_y_velocity = 0.0  
    mouse_accelerate = False
    mouse_brake = False
    
    # Fuel calculations: 5L per placed Fuel Tank
    num_tanks = sum(1 for part in car_parts if part.part_id == 6)
    max_fuel = num_tanks * 5 if num_tanks > 0 else 5
    current_fuel = max_fuel
    
    vehicle_parent.position = seat_entity.position
    vehicle_parent.rotation = (0, player.rotation_y, 0)
    
    # Store block positions in absolute scene coords before parenting transforms are applied
    block_positions = [[round(p.x, 2), round(p.y, 2), round(p.z, 2)] for p in car_parts]
    
    for part in car_parts:
        part.world_parent = vehicle_parent
        part.rel_pos = Vec3(part.position)

    send_net_msg("drive_start", {"blocks": block_positions})

    lowest_y_offset = 0.0
    for part in car_parts:
        bottom_edge = part.y - (part.scale_y / 2)
        if bottom_edge < lowest_y_offset: lowest_y_offset = bottom_edge
        
    player.enabled = False
    camera.world_parent = scene 
    is_driving = True

def exit_vehicle():
    global is_driving, mouse_accelerate, mouse_brake
    
    send_net_msg("drive_stop", {})
    
    if not in_build_zone(vehicle_parent.position):
        nearest = get_nearest_garage(vehicle_parent.position)
        vehicle_parent.position = Vec3(nearest.x, 5, nearest.z) 
    
    for part in car_parts:
        if part.part_id == 4:
            part.visual.y = PART_DATA[4]['offset'][1]
        part.world_parent = scene
        
    camera.parent = player.camera_pivot
    camera.position = (0,0,0); camera.rotation = (0,0,0)
    player.position = vehicle_parent.position + Vec3(3, 1, 0) 
    player.enabled = True
    mouse_accelerate = False
    mouse_brake = False
    is_driving = False 

# ==============================================================================
# --- PRESSURE PLATE HELPERS ---
# ==============================================================================
def save_vehicle_design():
    """Serialize current car_parts relative to the driver seat (or centroid) and write to vehicle_design.json."""
    if not car_parts:
        warning_text.color = color.red
        warning_text.text = "NO PARTS TO SAVE!"
        invoke(setattr, warning_text, 'text', '', delay=3)
        return
    # Anchor to driver seat if present, otherwise use centroid
    seat_parts = [p for p in car_parts if p.part_id == 5]
    if seat_parts:
        anchor = seat_parts[0].world_position
    else:
        avg_x = sum(p.world_position.x for p in car_parts) / len(car_parts)
        avg_y = sum(p.world_position.y for p in car_parts) / len(car_parts)
        avg_z = sum(p.world_position.z for p in car_parts) / len(car_parts)
        anchor = Vec3(avg_x, avg_y, avg_z)
    design = []
    for part in car_parts:
        rel = part.world_position - anchor
        design.append({
            "part_id": part.part_id,
            "rel_pos": [round(rel.x, 3), round(rel.y, 3), round(rel.z, 3)],
            "rot": [round(part.rotation_x, 1), round(part.rotation_y, 1), round(part.rotation_z, 1)]
        })
    with open('vehicle_design.json', 'w') as _f:
        json.dump(design, _f, indent=2)
    warning_text.color = color.green
    warning_text.text = "VEHICLE DESIGN SAVED!"
    invoke(setattr, warning_text, 'text', '', delay=3)
    invoke(setattr, warning_text, 'color', color.red, delay=3)

def load_vehicle_design():
    """Clear the current garage's parts and respawn the saved design from vehicle_design.json."""
    global car_parts
    if not os.path.exists('vehicle_design.json'):
        warning_text.color = color.red
        warning_text.text = "NO SAVED DESIGN FOUND!"
        invoke(setattr, warning_text, 'text', '', delay=3)
        return
    with open('vehicle_design.json', 'r') as _f:
        design = json.load(_f)
    curr_garage = get_nearest_garage(player.position)
    # Remove all local parts inside this garage's build zone
    to_remove = [
        p for p in car_parts
        if abs(p.world_position.x - curr_garage.x) <= 15 and abs(p.world_position.z - curr_garage.z) <= 15
    ]
    for part in to_remove:
        pos = part.world_position
        send_net_msg("break", {"pos": [pos.x, pos.y, pos.z]})
        if not unlimited_parts:
            PART_DATA[part.part_id]['inventory'] += 1
        car_parts.remove(part)
        destroy(part)
    # Respawn the saved layout centred on the garage floor
    load_anchor = Vec3(curr_garage.x, 2, curr_garage.z)
    for entry in design:
        part_id = entry["part_id"]
        rel = entry["rel_pos"]
        rot = entry["rot"]
        spawn_pos = Vec3(load_anchor.x + rel[0], load_anchor.y + rel[1], load_anchor.z + rel[2])
        custom_rot = (rot[0], rot[1], rot[2])
        VehiclePart(position=spawn_pos, part_id=part_id, custom_rot=custom_rot, local_build=True)
        send_net_msg("place", {"pos": [spawn_pos.x, spawn_pos.y, spawn_pos.z], "rot": list(custom_rot), "part_id": part_id})
    update_hotbar_ui()
    warning_text.color = color.yellow
    warning_text.text = "VEHICLE DESIGN LOADED!"
    invoke(setattr, warning_text, 'text', '', delay=3)
    invoke(setattr, warning_text, 'color', color.red, delay=3)

def update():
    global current_speed, vehicle_y_velocity, car_velocity, my_id, current_fuel, fuel_timer, is_drifting, skid_timer
    global player_last_on_save, player_last_on_load, _last_portal_time, remote_nametags
    global current_lap, total_laps, checkpoints_hit, lap_start_time, best_lap_time, current_lap_time, race_finished, checkpoint_entities
    global lap_text, lap_time_text, best_lap_text, race_status_text
    global checkpoint_hit_times, checkpoints_rendered, next_checkpoint_to_render
    global player_money, shop_ui_open, race_countdown, gp_lt_place_latched, gp_rt_break_latched

    gp_move_x = held_keys.get('gamepad left stick x', 0)
    gp_move_y = held_keys.get('gamepad left stick y', 0)
    gp_camera_x = held_keys.get('gamepad right stick x', 0)
    gp_camera_y = held_keys.get('gamepad right stick y', 0)

    if not is_driving:
        if abs(gp_move_x) < 0.15:
            gp_move_x = 0
        if abs(gp_move_y) < 0.15:
            gp_move_y = 0
        if abs(gp_camera_x) < 0.15:
            gp_camera_x = 0
        if abs(gp_camera_y) < 0.15:
            gp_camera_y = 0

        if gp_camera_x or gp_camera_y:
            player.rotation_y += gp_camera_x * 100 * time.dt
            player.camera_pivot.rotation_x -= gp_camera_y * 100 * time.dt
            player.camera_pivot.rotation_x = clamp(player.camera_pivot.rotation_x, -90, 90)

        if gp_move_x or gp_move_y:
            move_direction = (
                player.forward * gp_move_y
                + player.right * gp_move_x
            ).normalized()
            move_amount = move_direction * time.dt * player.speed
            feet_ray = raycast(
                player.position + Vec3(0, 0.5, 0),
                move_direction,
                traverse_target=scene,
                ignore=[player],
                distance=0.5,
                debug=False
            )
            head_ray = raycast(
                player.position + Vec3(0, player.height - 0.1, 0),
                move_direction,
                traverse_target=scene,
                ignore=[player],
                distance=0.5,
                debug=False
            )
            if not feet_ray.hit and not head_ray.hit:
                player.position += move_amount

    lt_value = held_keys.get('gamepad left trigger', 0)
    if not is_driving and mouse.locked and lt_value > 0.15:
        if not gp_lt_place_latched:
            gp_lt_place_latched = True
            input('gamepad lt place')
    else:
        gp_lt_place_latched = False

    rt_value = held_keys.get('gamepad right trigger', 0)
    if not is_driving and mouse.locked and rt_value > 0.15:
        if not gp_rt_break_latched:
            gp_rt_break_latched = True
            input('gamepad rt break')
    else:
        gp_rt_break_latched = False
    
    # --- Race Countdown Handler ---
    if race_countdown > -1.0:
        race_countdown -= time.dt
        if race_countdown > 2.0:
            countdown_text.color = color.red
            countdown_text.text = "3"
        elif race_countdown > 1.0:
            countdown_text.color = color.orange
            countdown_text.text = "2"
        elif race_countdown > 0.0:
            countdown_text.color = color.yellow
            countdown_text.text = "1"
        elif race_countdown > -0.8:
            countdown_text.color = color.lime
            countdown_text.text = "GO!"
            if lap_start_time == 0:
                lap_start_time = time.time()
        else:
            countdown_text.text = ""
            race_countdown = -1.0
            
    # Redundant/duplicate frame-polling shop updates removed to prevent extreme performance lag from Text rebuilds
    
    if is_multiplayer:
        messages_to_process = []
        with queue_lock:
            if net_queue:
                messages_to_process = list(net_queue)
                net_queue.clear()
                
        for msg in messages_to_process:
            if msg["type"] == "init":
                my_id = msg["id"]
                update_hotbar_ui()
                for b in msg["blocks"]:
                    coord = (round(b["pos"][0],2), round(b["pos"][1],2), round(b["pos"][2],2))
                    if coord not in remote_blocks:
                        VehiclePart(position=b["pos"], part_id=b["part_id"], custom_rot=b["rot"], local_build=False)
                
                # Load active driving states upon joining
                if "driving_vehicles" in msg:
                    for p_id, block_coords in msg["driving_vehicles"].items():
                        if p_id not in remote_vehicles:
                            remote_vehicles[p_id] = []
                        if p_id not in remote_players:
                            remote_players[p_id] = Entity(model='cube', color=color.blue, scale=(0.8, 0.6, 0.4), position=(0, 0.3, 0))
                            Entity(parent=remote_players[p_id], model='cube', color=color.red, scale=(1, 0.8, 0.5), position=(0, 1, 0))
                            Entity(parent=remote_players[p_id], model='cube', color=color.yellow, scale=(0.6, 0.6, 0.6), position=(0, 1.7, 0))
                        for coord in block_coords:
                            coord_key = (round(coord[0], 2), round(coord[1], 2), round(coord[2], 2))
                            if coord_key in remote_blocks:
                                part = remote_blocks[coord_key]
                                part.world_parent = remote_players[p_id]
                                remote_vehicles[p_id].append(part)
                        
            elif msg["type"] == "place":
                b = msg["data"]
                coord = (round(b["pos"][0],2), round(b["pos"][1],2), round(b["pos"][2],2))
                if coord not in remote_blocks:
                    VehiclePart(position=b["pos"], part_id=b["part_id"], custom_rot=b["rot"], local_build=False)
                    
            elif msg["type"] == "break":
                pos = msg["data"]["pos"]
                coord_key = (round(pos[0],2), round(pos[1],2), round(pos[2],2))
                if coord_key in remote_blocks:
                    for r_parts in remote_vehicles.values():
                        if remote_blocks[coord_key] in r_parts:
                            r_parts.remove(remote_blocks[coord_key])
                    destroy(remote_blocks[coord_key])
                    del remote_blocks[coord_key]
                    
            elif msg["type"] == "sync_players":
                for p_id, p_data in msg["players"].items():
                    if p_id == my_id: continue
                    
                    # 1. Sanitize Inbound data
                    coords = [p_data.get("x"), p_data.get("y"), p_data.get("z"), p_data.get("rot_y")]
                    if any(c is None or c != c for c in coords): 
                        continue 
                        
                    if p_id not in remote_players:
                        remote_players[p_id] = Entity(model='cube', color=color.orange, scale=(1.5, 1, 3))
                    # Create floating username nametag if not yet created
                    if p_id not in remote_nametags:
                        uname = p_data.get("username", p_id)
                        remote_nametags[p_id] = Text(
                            text=uname,
                            parent=scene,
                            scale=12,
                            color=color.white,
                            origin=(0, 0)
                        )
                    target_pos = Vec3(p_data["x"], p_data["y"], p_data["z"])
                    remote_players[p_id].position = lerp(remote_players[p_id].position, target_pos, time.dt * 15)
                    remote_players[p_id].rotation_y = p_data["rot_y"]
                    # Float nametag 2.5 units above the player
                    remote_nametags[p_id].position = remote_players[p_id].world_position + Vec3(0, 2.5, 0)
                    
            elif msg["type"] == "player_left":
                p_id = msg["id"]
                if p_id in remote_nametags:
                    destroy(remote_nametags[p_id])
                    del remote_nametags[p_id]
                if p_id in remote_players:
                    destroy(remote_players[p_id])
                    del remote_players[p_id]
                if p_id in remote_vehicles:
                    for part in remote_vehicles[p_id]:
                        if part and not part.destroyed:
                            part.world_parent = scene
                    del remote_vehicles[p_id]
                    
            elif msg["type"] == "drive_start":
                p_id = msg["id"]
                block_coords = msg["blocks"]
                if p_id not in remote_players:
                    remote_players[p_id] = Entity(model='cube', color=color.orange, scale=(1.5, 1, 3))
                if p_id not in remote_vehicles:
                    remote_vehicles[p_id] = []
                for coord in block_coords:
                    coord_key = (round(coord[0], 2), round(coord[1], 2), round(coord[2], 2))
                    if coord_key in remote_blocks:
                        part = remote_blocks[coord_key]
                        part.world_parent = remote_players[p_id]
                        remote_vehicles[p_id].append(part)
                        
            elif msg["type"] == "drive_stop":
                p_id = msg["id"]
                if p_id in remote_vehicles:
                    for part in remote_vehicles[p_id]:
                        if part and not part.destroyed:
                            part.world_parent = scene
                    remote_vehicles[p_id].clear()

        # 2. Sanitize Outbound data
        my_pos = vehicle_parent.position if is_driving else player.position
        my_rot = vehicle_parent.rotation_y if is_driving else player.rotation_y
        
        if not (my_pos.x != my_pos.x or my_pos.y != my_pos.y or my_pos.z != my_pos.z):
            send_net_msg("move", {"x": my_pos.x, "y": my_pos.y, "z": my_pos.z, "rot_y": my_rot, "is_driving": is_driving, "username": username})

    if is_driving and vehicle_parent.y < -30:
        exit_vehicle()
    elif not is_driving and player.y < -30:
        nearest = get_nearest_garage(player.position)
        player.position = (nearest.x, 2, nearest.z - 10)

    if not is_driving and mouse.locked:
        hit = mouse.hovered_entity
        data = PART_DATA[selected_block_type]
        model_name = data['model']
        hologram_visual.model = model_name
        hologram_visual.scale = data['scale']
        hologram_visual.position = data.get('offset', (0, 0, 0))
        hologram_visual.texture = 'white_cube' if model_name == 'cube' else None

        if selected_block_type == 9 and isinstance(hit, VehiclePart) and hit.part_id == 9:
            extend_dir = get_wing_extend_dir(hit)
            target_pos = Vec3(
                round(hit.x + extend_dir.x, 2),
                round(hit.y + extend_dir.y, 2),
                round(hit.z + extend_dir.z, 2)
            )
            if not any(distance(p.position, target_pos) < 0.1 for p in car_parts):
                can_place = in_build_zone(target_pos) and (unlimited_parts or PART_DATA[9]['inventory'] > 0)
                hologram.enabled = True
                hologram.position = target_pos
                hologram.rotation = hit.rotation
                hologram_visual.color = PART_DATA[9]['color'] if can_place else color.red
                hologram_visual.alpha = 0.5
            else:
                hologram.enabled = False
        else:
            hologram.enabled = True
            build_pos, custom_rotation, is_valid = get_build_pos_rot()
            if build_pos:
                hologram.position = build_pos; hologram.rotation = custom_rotation
                hologram_visual.color = data['color'] if is_valid else color.red
                hologram_visual.alpha = 0.5
            else: hologram.enabled = False
    else:
        hologram.enabled = False
        speedo_bg.enabled = False
    
    if is_driving:
        if race_countdown > 0.0:
            current_speed = 0.0
            car_velocity = Vec3(0, 0, 0)
            vehicle_parent.position = Vec3(race_center.x, 3, race_center.z - 105)
            vehicle_parent.rotation_y = 0
            
            # Lock camera behind the starting spot so they see the vehicle/countdown
            ideal_cam_pos = vehicle_parent.position - (vehicle_parent.forward * 12) + Vec3(0, 4, 0)
            camera.position = lerp(camera.position, ideal_cam_pos, time.dt * 7)
            camera.look_at(vehicle_parent.position + vehicle_parent.forward * 3 + Vec3(0, 1.5, 0))
            camera.rotation_z = 0
            return
            
        total_thrusters = sum(1 for part in car_parts if part.part_id == 7)
        bottom_thrusters = sum(1 for part in car_parts if part.part_id == 7 and part.y < -0.1)
        # Suspension count: each suspension part improves braking and drift stability
        suspension_count = sum(1 for part in car_parts if part.part_id == 3)
        suspension_boost = 1.0 + suspension_count * 0.25  # 25% braking boost per suspension
        wing_count = sum(1 for part in car_parts if part.part_id in (9, 10))
        wing_grip_boost = 1.0 + wing_count * 0.12
        is_ctrl_held = held_keys['left control'] or held_keys['control'] or held_keys['gamepad x']
        
        # Update thruster colors depending on activation, spin wheels, and vibrate V8 engines
        for part in car_parts:
            if part.part_id == 7:
                if is_ctrl_held:
                    part.visual.color = color.orange
                    part.visual.scale = Vec3(1.08, 1.08, 1.08) if time.time() % 0.2 > 0.1 else Vec3(0.95, 0.95, 0.95)
                else:
                    part.visual.color = PART_DATA[7]['color']
                    part.visual.scale = Vec3(*PART_DATA[7]['scale'])
            elif part.part_id == 2:  # Spin tires proportional to forward/reverse speed
                part.visual.rotation_x += current_speed * 45 * time.dt
            elif part.part_id == 4:  # Subtle V8 engine vibration scaled by speed/throttle
                rpm_shake = 0.003 + abs(current_speed) * 0.0004
                part.visual.y = PART_DATA[4]['offset'][1] + math.sin(time.time() * 50) * rpm_shake

        is_grounded = False
        ray = raycast(vehicle_parent.world_position + Vec3(0, 1, 0), Vec3(0, -1, 0), ignore=car_parts, distance=200)
        if ray.hit:
            target_seat_y = ray.world_point.y - lowest_y_offset 
            if vehicle_parent.y > target_seat_y + 0.05:
                # We are in the air!
                if is_ctrl_held and bottom_thrusters > 0:
                    upward_thrust = bottom_thrusters * 40.0
                    vehicle_y_velocity += (upward_thrust - 25) * time.dt
                else:
                    vehicle_y_velocity -= 25 * time.dt
                
                vehicle_y_velocity = clamp(vehicle_y_velocity, -50.0, bottom_thrusters * 25.0 if bottom_thrusters > 0 else 50.0)
                vehicle_parent.y += vehicle_y_velocity * time.dt
            else:
                # We are on the ground!
                is_grounded = True
                if is_ctrl_held and bottom_thrusters > 0:
                    vehicle_y_velocity = bottom_thrusters * 15.0  # Launch off the ground!
                    vehicle_parent.y += vehicle_y_velocity * time.dt
                    is_grounded = False
                else:
                    vehicle_parent.y = target_seat_y
                    vehicle_y_velocity = 0
        else:
            # Beyond raycast range or in empty air
            if is_ctrl_held and bottom_thrusters > 0:
                upward_thrust = bottom_thrusters * 40.0
                vehicle_y_velocity += (upward_thrust - 25) * time.dt
            else:
                vehicle_y_velocity -= 25 * time.dt
            
            vehicle_y_velocity = clamp(vehicle_y_velocity, -50.0, bottom_thrusters * 25.0 if bottom_thrusters > 0 else 50.0)
            vehicle_parent.y += vehicle_y_velocity * time.dt

        # Wings reduce fall speed (gliding) when airborne
        if wing_count > 0 and not is_grounded:
            vehicle_y_velocity += min(wing_count * 1.2, 8.0) * abs(current_speed) * 0.02 * time.dt

        # Input and Fuel Management
        temp_max_speed = max_speed
        if current_fuel > 0:
            thrust_accel = 0.0
            if is_ctrl_held and total_thrusters > 0:
                thrust_accel = total_thrusters * 40.0
                temp_max_speed += total_thrusters * 15.0

            # Gamepad analog triggers / stick y (combined with keyboard)
            gp_accel  = held_keys.get('gamepad right trigger', 0)
            gp_brake  = held_keys.get('gamepad left trigger', 0)

            is_accel = held_keys['w'] or mouse_accelerate or gp_accel > 0.15
            is_brake = held_keys['s'] or mouse_brake or gp_brake > 0.15

            if is_accel:
                accel_factor = gp_accel if gp_accel > 0.15 else 1.0
                current_speed += (acceleration + thrust_accel) * accel_factor * time.dt
            elif is_ctrl_held and total_thrusters > 0:
                current_speed += thrust_accel * time.dt
            elif is_brake:
                brake_factor = gp_brake if gp_brake > 0.15 else 1.0
                decel_amount = deceleration * suspension_boost * brake_factor
                current_speed -= decel_amount * time.dt
            else:
                current_speed = lerp(current_speed, 0, time.dt * 2)
            
            # Drifting reduces speed
            if is_drifting:
                current_speed *= 0.95
            
            # Fuel Consumption Loop - 1 unit every 30 seconds
            fuel_timer += time.dt
            if fuel_timer >= 30.0:
                current_fuel -= 1
                fuel_timer = 0.0
                if current_fuel < 0: current_fuel = 0
        else:
            current_speed = lerp(current_speed, 0, time.dt * 2)

        active_max_speed = temp_max_speed if (is_ctrl_held and total_thrusters > 0) else max_speed
        current_speed = clamp(current_speed, -active_max_speed * 0.5, active_max_speed)
        
        if abs(current_speed) > 0.1:
            turn_direction = 1 if current_speed > 0 else -1
            # Smooth turning - increased during drift for responsive control
            turn_speed = 120 if is_drifting else 75
            # Gamepad left stick x gives analog steering (proportional to tilt)
            gp_steer = held_keys.get('gamepad left stick x', 0)
            if held_keys['a'] or gp_steer < -0.15:
                stick_factor = abs(gp_steer) if abs(gp_steer) > 0.15 else 1.0
                vehicle_parent.rotation_y -= turn_speed * turn_direction * stick_factor * time.dt
            if held_keys['d'] or gp_steer > 0.15:
                stick_factor = abs(gp_steer) if abs(gp_steer) > 0.15 else 1.0
                vehicle_parent.rotation_y += turn_speed * turn_direction * stick_factor * time.dt
                
        # --- DRIFTING MOMENTUM CORE ENGINE ---
        target_velocity = vehicle_parent.forward * current_speed
        gp_steer_check = abs(held_keys.get('gamepad left stick x', 0)) > 0.15
        is_turning = held_keys['a'] or held_keys['d'] or gp_steer_check
        if is_drifting and is_turning:
            drift_factor = 0.8 * (1.0 + suspension_count * 0.5) * wing_grip_boost
        elif is_turning:
            drift_factor = 1.8 * (1.0 + suspension_count * 0.3) * wing_grip_boost
        else:
            drift_factor = 5.5 * (1.0 + suspension_count * 0.1) * wing_grip_boost
        car_velocity = lerp(car_velocity, target_velocity, time.dt * drift_factor)
        vehicle_parent.position += car_velocity * time.dt
                
        # Screen Text updates with speedometer, fuel gauge, and drift indicator
        drift_indicator = " [DRIFTING!]" if is_drifting else ""
        if is_ctrl_held and total_thrusters > 0:
            if bottom_thrusters > 0:
                drift_indicator += " [THRUST UP!]"
            else:
                drift_indicator += " [THRUST ENGAGED!]"
        speedometer.text = f"SPEED: {int(abs(current_speed * 4.2))} km/h{drift_indicator}"
        fuel_text.text = f"FUEL: {int(current_fuel)}/{int(max_fuel)} L"
        
        speedo_bg.enabled = True
        safe_max = max(active_max_speed, 0.001)
        ratio = clamp(abs(current_speed) / safe_max, 0.0, 1.0)
        target_angle = lerp(speedo_min_angle, speedo_max_angle, ratio)
        speedo_needle_pivot.rotation_z = lerp(speedo_needle_pivot.rotation_z, target_angle, time.dt * 12)

        ideal_cam_pos = vehicle_parent.position - (vehicle_parent.forward * 12) + Vec3(0, 4, 0)
        camera.position = lerp(camera.position, ideal_cam_pos, time.dt * 7)
        camera.look_at(vehicle_parent.position + vehicle_parent.forward * 3 + Vec3(0, 1.5, 0))
        camera.rotation_z = 0

    # --- Portal fill pulsation ---
    _pulse = abs(math.sin(time.time() * 3)) * 0.4 + 0.6
    portal_fill.color = color.rgba(int(180 * _pulse), 0, 255, 150)
    return_fill.color = color.rgba(0, int(220 * _pulse), 255, 150)

    # --- Billboard: portal labels and nametags always face the camera ---
    portal_label.look_at(camera.world_position)
    _return_label.look_at(camera.world_position)
    for _nt in remote_nametags.values():
        _nt.look_at(camera.world_position)

    # --- Vehicle portal teleport (XZ distance, vehicle-only) ---
    _now = time.time()
    if is_driving and (_now - _last_portal_time) > portal_cooldown:
        _vx, _vz = vehicle_parent.x, vehicle_parent.z
        # Enter portal: warp to race arena start line
        _enter_dist = (((_vx - portal_pos.x)**2) + ((_vz - portal_pos.z)**2)) ** 0.5
        if _enter_dist < 6:
            vehicle_parent.position = Vec3(race_center.x, 3, race_center.z - 105)
            vehicle_parent.rotation_y = 0
            car_velocity = Vec3(0, 0, 0)
            _last_portal_time = _now
            warning_text.color = color.green
            warning_text.text = "ENTERING RACE ARENA!"
            # initialize lap timer and checkpoints
            lap_start_time = 0  # Starts precisely when the countdown hits GO!
            race_countdown = 3.0
            current_lap = 1
            checkpoints_hit.clear()
            checkpoint_hit_times.clear()
            race_finished = False
            race_status_text.text = ''
            # Reset checkpoint visibility
            for i, cp in enumerate(checkpoint_entities):
                cp.enabled = (i < 3)
            checkpoints_rendered.clear()
            for i in range(3):
                checkpoints_rendered.add(i)
            next_checkpoint_to_render = 3
            invoke(setattr, warning_text, 'text', '', delay=2)
            invoke(setattr, warning_text, 'color', color.red, delay=2)
        # Exit portal: warp back to garages
        _exit_dist = (((_vx - return_portal_pos.x)**2) + ((_vz - return_portal_pos.z)**2)) ** 0.5
        if _exit_dist < 6:
            vehicle_parent.position = Vec3(portal_pos.x + 5, 3, portal_pos.z)
            vehicle_parent.rotation_y = 180
            car_velocity = Vec3(0, 0, 0)
            _last_portal_time = _now
            warning_text.color = color.cyan
            warning_text.text = "RETURNED TO GARAGE"
            # leave race - clear all lap UI
            lap_start_time = 0
            race_status_text.text = ''
            lap_text.text = ''
            lap_time_text.text = ''
            best_lap_text.text = ''
            invoke(setattr, warning_text, 'text', '', delay=2)
            invoke(setattr, warning_text, 'color', color.red, delay=2)

    # --- Lap / Checkpoint detection and UI updates ---
    if is_driving and lap_start_time and not race_finished:
        # update current lap timer
        current_lap_time = time.time() - lap_start_time
        lap_text.text = f"LAP {current_lap}/{total_laps}"
        # format time mm:ss.xx
        mins = int(current_lap_time // 60)
        secs = current_lap_time % 60
        lap_time_text.text = f"TIME {mins:02d}:{secs:05.2f}"
        if best_lap_time:
            bm = int(best_lap_time // 60)
            bs = best_lap_time % 60
            best_lap_text.text = f"BEST {bm:02d}:{bs:05.2f}"

        # checkpoint progression (ordered)
        next_idx = len(checkpoints_hit)
        if next_idx < len(checkpoint_entities):
            cp = checkpoint_entities[next_idx]
            if cp.enabled and distance(vehicle_parent.position, cp.position) < 8:
                checkpoints_hit.append(next_idx)
                checkpoint_hit_times[next_idx] = time.time()
                warning_text.color = color.yellow
                warning_text.text = f"CHECKPOINT {next_idx+1}"
                invoke(setattr, warning_text, 'text', '', delay=1.5)

        # handle checkpoint disappearance after 1 second
        checkpoints_to_remove = []
        for cp_idx, hit_time in checkpoint_hit_times.items():
            if time.time() - hit_time > 1.0:
                if cp_idx < len(checkpoint_entities):
                    checkpoint_entities[cp_idx].enabled = False
                    checkpoints_rendered.discard(cp_idx)
                    checkpoints_to_remove.append(cp_idx)
                # render next checkpoint if available
                if next_checkpoint_to_render < len(checkpoint_entities):
                    checkpoint_entities[next_checkpoint_to_render].enabled = True
                    checkpoints_rendered.add(next_checkpoint_to_render)
                    next_checkpoint_to_render = next_checkpoint_to_render + 1
        for idx in checkpoints_to_remove:
            del checkpoint_hit_times[idx]

        # crossing start/finish to complete a lap
        if distance(vehicle_parent.position, start_line.position) < 10 and len(checkpoints_hit) == len(checkpoint_entities) and (time.time() - lap_start_time) > 3:
            lap_time = time.time() - lap_start_time
            # record best lap
            if best_lap_time is None or lap_time < best_lap_time:
                best_lap_time = lap_time
            current_lap += 1
            if current_lap > total_laps:
                race_finished = True
                race_status_text.text = f"RACE FINISHED - LAST LAP {lap_time:0.2f}s"
                warning_text.color = color.lime
                warning_text.text = "RACE FINISHED!"
            else:
                # prepare next lap
                lap_start_time = time.time()
                checkpoints_hit.clear()
                checkpoint_hit_times.clear()
                checkpoints_rendered.clear()
                next_checkpoint_to_render = 3
                # re-enable first 3 checkpoints
                for i in range(3):
                    checkpoint_entities[i].enabled = True
                    checkpoints_rendered.add(i)
                warning_text.color = color.cyan
                warning_text.text = f"LAP {current_lap} START!"
            invoke(setattr, warning_text, 'text', '', delay=3)

    # --- Pressure Plate Step Detection (on-foot only) ---
    if not is_driving:
        px, pz = player.x, player.z
        on_save = any(abs(px - sp.x) < 1.8 and abs(pz - sp.z) < 1.8 for sp in save_plates)
        on_load = any(abs(px - lp.x) < 1.8 and abs(pz - lp.z) < 1.8 for lp in load_plates)
        if on_save and not player_last_on_save:
            save_vehicle_design()
        if on_load and not player_last_on_load:
            load_vehicle_design()
        player_last_on_save = on_save
        player_last_on_load = on_load

    # --- Rotate floating plate indicator symbols ---
    for sym in rotating_symbols:
        sym.rotation_y += time.dt * 60

if not is_multiplayer:
    VehiclePart(position=(-50, 2, 0), part_id=1, local_build=True)
    update_hotbar_ui()

connect_to_lan()
app.run()
