from flask import Flask, render_template, request, jsonify, send_from_directory, abort
import os
# Add this import for safe_join
from werkzeug.utils import safe_join
import serial
import serial.tools.list_ports
import threading
import time
import json

app = Flask(__name__)

# === Serial Setup ===
def get_serial_port():
    ports = serial.tools.list_ports.comports()
    for p in ports:
        if 'Arduino' in p.description or 'USB' in p.description:
            return p.device
    return 'COM6'

def ensure_serial():
    global ser
    # Always try to reopen the serial port if not open
    try:
        # Try to close if already open but not working
        if ser is not None:
            if ser.is_open:
                # Test with a simple operation to check if still alive
                try:
                    ser.in_waiting  # Will raise if port is gone
                    return True
                except Exception:
                    try:
                        ser.close()
                    except Exception:
                        pass
                    ser = None
            else:
                try:
                    ser.close()
                except Exception:
                    pass
                ser = None
        # Try to open a new serial connection
        ser_port = get_serial_port()
        if ser_port:
            ser = serial.Serial(ser_port, 115200, timeout=1)
            return ser.is_open
        else:
            ser = None
            return False
    except Exception:
        ser = None
        return False

try:
    ser = serial.Serial(get_serial_port(), 115200, timeout=1)
except Exception as e:
    ser = None

def send_dmx(channel, value):
    global ser
    if 1 <= channel <= 512 and 0 <= value <= 255:
        high = (channel >> 8) & 0xFF
        low = channel & 0xFF
        # Always try to ensure serial is open before every send
        if ensure_serial():
            data = bytes([high, low, value])
            try:
                ser.write(data)
            except Exception:
                try:
                    ser.close()
                except Exception:
                    pass
                ser = None  # Mark serial as closed/broken
                time.sleep(0.5)  # Avoid busy loop if device is unplugged
        else:
            if ser is not None:
                try:
                    ser.close()
                except Exception:
                    pass
            ser = None
            time.sleep(0.5)  # Avoid busy loop if device is unplugged

# === Program State ===
program_queue = []
playing_program = False
pause_program = False
loop_modes = ["none", "files", "steps"]
loop_mode = "none"
speed = 1.0
current_index = 0

# Add a lock to serialize playback
playback_lock = threading.Lock()
playback_thread = None

# === Program Creation State ===
program_steps = []
program_mode = False
current_program_name = "program"

# Add these globals to track progress
current_playing_file = None
current_playing_step = 0
current_playing_step_count = 0

# Add this global to track slider speed override
use_slider_speed = True

# === API Endpoints ===

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/set', methods=['POST'])
def set_dmx():
    global playing_program
    if playing_program:
        # Ignore manual DMX set requests during playback
        return jsonify({'status': 'ignored', 'message': 'Playback in progress'})
    data = request.json
    try:
        start = int(data['start'])
        end = int(data['end'])
        values = list(map(int, data['values']))
        for light in range(start, end + 1):
            base = (light - 1) * 7 + 1
            for i in range(7):
                send_dmx(base + i, values[i])
        return jsonify({'status': 'success'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/load', methods=['POST'])
def load_programs():
    global program_queue
    files = request.json.get('files', [])
    for f in files:
        if f not in program_queue:
            program_queue.append(f)
    return jsonify({'status': 'success', 'queue': program_queue})

@app.route('/remove', methods=['POST'])
def remove_program():
    global program_queue
    idx = request.json.get('index')
    try:
        idx = int(idx)
        if 0 <= idx < len(program_queue):
            del program_queue[idx]
        return jsonify({'status': 'success', 'queue': program_queue})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/set_loop_mode', methods=['POST'])
def set_loop_mode():
    global loop_mode
    mode = request.json.get('mode')
    if mode in loop_modes:
        loop_mode = mode
        return jsonify({'status': 'success', 'loop_mode': loop_mode})
    return jsonify({'status': 'error', 'message': 'Invalid mode'})

@app.route('/set_speed', methods=['POST'])
def set_speed():
    global speed
    try:
        speed = float(request.json.get('speed', 1.0))
        return jsonify({'status': 'success', 'speed': speed})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/play', methods=['POST'])
def play_program():
    global playing_program, pause_program, current_index, playback_thread
    with playback_lock:
        if not program_queue:
            return jsonify({'status': 'error', 'message': 'No programs loaded'})
        if playing_program:
            return jsonify({'status': 'error', 'message': 'Already playing'})
        playing_program = True
        pause_program = False
        current_index = 0
        playback_thread = threading.Thread(target=run_program_queue, daemon=True)
        playback_thread.start()
    return jsonify({'status': 'started'})

@app.route('/stop', methods=['POST'])
def stop_program():
    global playing_program, pause_program, current_playing_file, current_playing_step, current_playing_step_count, playback_thread
    with playback_lock:
        playing_program = False
        pause_program = False
        current_playing_file = None
        current_playing_step = 0
        current_playing_step_count = 0
    # Optionally: join the thread if needed (non-blocking here)
    return jsonify({'status': 'stopped'})

@app.route('/pause', methods=['POST'])
def pause():
    global pause_program
    pause_program = True
    return jsonify({'status': 'paused'})

@app.route('/resume', methods=['POST'])
def resume():
    global pause_program
    pause_program = False
    return jsonify({'status': 'resumed'})

@app.route('/start_program_mode', methods=['POST'])
def start_program_mode():
    global program_steps, program_mode, current_program_name
    data = request.json
    # Reset the list in-place and also rebind to a new list to avoid reference issues
    program_steps.clear()
    program_steps[:] = []
    program_mode = True
    current_program_name = data.get('name', 'program')
    return jsonify({'status': 'started', 'name': current_program_name})

@app.route('/save_step', methods=['POST'])
def save_step():
    global program_steps
    data = request.json
    # Accept per-light values: values = [[...], [...], ...] for each light in range
    start = int(data['start'])
    end = int(data['end'])
    values = data['values']
    # Validate: values should be a list of lists, length == (end-start+1)
    if not (isinstance(values, list) and len(values) == (end - start + 1) and all(isinstance(v, list) and len(v) == 7 for v in values)):
        return jsonify({'status': 'error', 'message': 'Invalid values format'})
    step = {
        'start': start,
        'end': end,
        'values': values,
        'duration': float(data.get('duration', 1.0))
    }
    program_steps.append(step)
    return jsonify({'status': 'step_saved', 'step_count': len(program_steps)})

@app.route('/finalize_program', methods=['POST'])
def finalize_program():
    global program_steps, program_mode, current_program_name
    folder = "programs"
    os.makedirs(folder, exist_ok=True)
    # Do not save if there are no steps
    if not program_steps:
        program_mode = False
        return jsonify({'status': 'no_steps', 'message': 'No steps to save'})
    filename = os.path.join(folder, f"{current_program_name}.json")
    with open(filename, "w") as f:
        json.dump(program_steps, f, indent=4)
    program_mode = False
    return jsonify({'status': 'saved', 'filename': filename, 'steps': len(program_steps)})

@app.route('/list_programs', methods=['GET'])
def list_programs():
    folder = "programs"
    os.makedirs(folder, exist_ok=True)
    files = [f for f in os.listdir(folder) if f.endswith('.json')]
    return jsonify({'files': files})

@app.route('/programs')
def list_program_files():
    folder = "programs"
    os.makedirs(folder, exist_ok=True)
    files = [f for f in os.listdir(folder) if f.endswith('.json')]
    # Simple HTML listing for mobile
    links = [f'<a href="/programs/{fname}" download>{fname}</a>' for fname in files]
    return "<h2>Saved Programs</h2>" + "<br>".join(links) if links else "<p>No saved programs.</p>"

@app.route('/programs/<path:filename>')
def download_program_file(filename):
    folder = "programs"
    # Security: Only allow files in the programs folder and with .json extension, and prevent path traversal
    if "/" in filename or "\\" in filename or not filename.endswith('.json'):
        abort(404)
    abs_folder = os.path.abspath(folder)
    abs_file = os.path.abspath(os.path.join(folder, filename))
    if not abs_file.startswith(abs_folder) or not os.path.isfile(abs_file):
        abort(404)
    return send_from_directory(abs_folder, filename, as_attachment=True)

@app.route('/status', methods=['GET'])
def status():
    return jsonify({
        'playing': playing_program,
        'paused': pause_program,
        'current_file': current_playing_file,
        'current_step': current_playing_step,
        'step_count': current_playing_step_count,
        'queue': program_queue,
        'current_index': current_index if playing_program else None,
        'loop_mode': loop_mode,
        'speed': speed
    })

@app.route('/upload_program', methods=['POST'])
def upload_program():
    folder = "programs"
    os.makedirs(folder, exist_ok=True)
    files = request.files.getlist('files')
    saved = []
    for file in files:
        filename = file.filename
        if filename and filename.endswith('.json'):
            save_path = os.path.join(folder, filename)
            file.save(save_path)
            saved.append(filename)
    return jsonify({'status': 'success', 'saved': saved})

@app.route('/arduino_status')
def arduino_status():
    # Always check serial port status fresh
    connected = ensure_serial()
    return jsonify({'connected': connected})

@app.route('/set_use_slider_speed', methods=['POST'])
def set_use_slider_speed():
    global use_slider_speed
    # Accept both bool and string "true"/"false"
    val = request.json.get('use_slider_speed', True)
    if isinstance(val, str):
        use_slider_speed = val.lower() == "true"
    else:
        use_slider_speed = bool(val)
    return jsonify({'status': 'success', 'use_slider_speed': use_slider_speed})

@app.route('/delete_program_file', methods=['POST'])
def delete_program_file():
    folder = "programs"
    os.makedirs(folder, exist_ok=True)
    fname = request.json.get('filename')
    if not fname or "/" in fname or "\\" in fname or not fname.endswith('.json'):
        return jsonify({'status': 'error', 'message': 'Invalid filename'})
    abs_folder = os.path.abspath(folder)
    abs_file = os.path.abspath(os.path.join(folder, fname))
    if not abs_file.startswith(abs_folder) or not os.path.isfile(abs_file):
        return jsonify({'status': 'error', 'message': 'File not found'})
    # Prevent deleting if file is loaded in queue
    if any((fname == os.path.basename(qf) or fname == qf or qf.replace("\\", "/").endswith(fname)) for qf in program_queue):
        return jsonify({'status': 'error', 'message': 'File is loaded and cannot be deleted'})
    try:
        os.remove(abs_file)
        return jsonify({'status': 'success'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

def run_program_queue():
    global playing_program, pause_program, current_index
    global current_playing_file, current_playing_step, current_playing_step_count, use_slider_speed, speed
    with playback_lock:
        if not playing_program:
            return
        local_thread = threading.current_thread()
    try:
        while True:
            with playback_lock:
                if not playing_program or not program_queue:
                    break
                filename = program_queue[current_index]
                current_playing_file = filename
            try:
                with open(filename, "r") as f:
                    steps = json.load(f)
            except Exception:
                with playback_lock:
                    current_index += 1
                continue
            step_index = 0
            with playback_lock:
                current_playing_step_count = len(steps)
            while True:
                with playback_lock:
                    if not playing_program or not steps:
                        break
                    step = steps[step_index]
                    current_playing_step = step_index + 1
                start = step['start']
                end = step['end']
                values = step['values']
                step_duration = float(step.get('duration', 1.0))
                # Use slider speed if enabled, otherwise use saved duration
                total_sleep = speed if use_slider_speed else max(0.1, min(step_duration, 10.0))
                slept = 0
                interval = 0.01
                for light in range(start, end + 1):
                    base = (light - 1) * 7 + 1
                    for i in range(7):
                        try:
                            send_dmx(base + i, values[i])
                        except Exception:
                            pass
                while True:
                    with playback_lock:
                        if not playing_program:
                            break
                        paused = pause_program
                    if not playing_program:
                        break
                    if paused:
                        time.sleep(interval)
                        continue
                    if slept >= total_sleep:
                        break
                    time.sleep(min(interval, total_sleep - slept))
                    slept += interval
                with playback_lock:
                    if not playing_program:
                        break
                    step_index += 1
                    if loop_mode == "steps" and step_index == len(steps):
                        step_index = 0
                    elif step_index == len(steps):
                        break
            with playback_lock:
                current_playing_step = 0
                current_playing_step_count = 0
                if loop_mode == "files" and playing_program:
                    current_index = (current_index + 1) % len(program_queue)
                    if current_index == 0 and loop_mode != "files":
                        break
                else:
                    current_index += 1
                    if current_index >= len(program_queue):
                        break
        # Reset state at end
        with playback_lock:
            playing_program = False
            pause_program = False
            current_playing_file = None
            current_playing_step = 0
            current_playing_step_count = 0
    except Exception:
        with playback_lock:
            playing_program = False
            pause_program = False
            current_playing_file = None
            current_playing_step = 0
            current_playing_step_count = 0

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000)