import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
import serial
import serial.tools.list_ports
import threading
import time
import os
import json

# === Serial Setup ===
def get_serial_port():
    ports = serial.tools.list_ports.comports()
    for p in ports:
        if 'Arduino' in p.description or 'USB' in p.description:
            return p.device
    return 'COM6'

try:
    ser = serial.Serial(get_serial_port(), 115200, timeout=1)
except Exception as e:
    print("⚠️ Serial error:", e)
    ser = None

def send_dmx(channel, value):
    if 1 <= channel <= 512 and 0 <= value <= 255:
        high = (channel >> 8) & 0xFF
        low = channel & 0xFF
        if ser and ser.is_open:
            ser.write(bytes([high, low, value]))

# === GUI ===
root = tk.Tk()
root.title("DMX Program Controller")
bg_color = "#1e1e1e"
fg_color = "#ffffff"
highlight = "#00ffff"
root.configure(bg=bg_color)

# Light selection (Entry widgets)
tk.Label(root, text="Start Light:", bg=bg_color, fg=fg_color).grid(row=0, column=0)
start_selector = tk.Entry(root, width=5)
start_selector.insert(0, "1")
start_selector.grid(row=0, column=1)

tk.Label(root, text="End Light:", bg=bg_color, fg=fg_color).grid(row=0, column=2)
end_selector = tk.Entry(root, width=5)
end_selector.insert(0, "1")
end_selector.grid(row=0, column=3)

# Sliders and labels
labels = ["Brightness", "Red", "Green", "Blue", "Flash", "Pattern", "Speed"]
slider_vars = []
value_labels = []
slider_widgets = []
for i, lbl in enumerate(labels):
    tk.Label(root, text=lbl, bg=bg_color, fg=fg_color).grid(row=1, column=i)
    var = tk.IntVar()
    slider = ttk.Scale(root, from_=255, to=0, variable=var, orient="vertical", length=200,
                       command=lambda val, idx=i: update_light_range())
    slider.grid(row=2, column=i)
    val_lbl = tk.Label(root, text="0", bg=bg_color, fg=highlight)
    val_lbl.grid(row=3, column=i)
    slider_vars.append(var)
    value_labels.append(val_lbl)
    slider_widgets.append(slider)

# Light number display
light_number_label = tk.Label(root, text="", bg=bg_color, fg=highlight)
light_number_label.grid(row=4, column=7, columnspan=7, sticky="w")

def show_light_numbers(start, end):
    if start == end:
        light_number_label.config(text=f"Light: {start}")
    else:
        light_number_label.config(text=f"Lights: {start} - {end}")

def hide_light_numbers():
    light_number_label.config(text="")

# Color preview
color_frame = tk.Frame(root, bg=bg_color)
color_frame.grid(row=4, column=0, columnspan=7, pady=10)
tk.Label(color_frame, text="RGB Preview", fg=fg_color, bg=bg_color).pack()
color_box = tk.Label(color_frame, text="      ", bg="#000000", width=20, height=2, relief="sunken")
color_box.pack()

# Program controls and state
program_steps = []
program_mode = False
playing_program = False
pause_program = False
current_program_name = "program"
program_queue = []
program_speeds = {}

# Speed controls
speed_var = tk.DoubleVar(value=1.0)
speed_slider = ttk.Scale(root, from_=0.1, to=10.0, variable=speed_var, orient="horizontal", length=400)
speed_value_label = tk.Label(root, text="1.0s", bg=bg_color, fg=highlight)
def update_speed_label(val):
    speed_value_label.config(text=f"{float(val):.1f}s")
speed_slider.config(command=update_speed_label)
speed_label = tk.Label(root, text="Speed (sec):", bg=bg_color, fg=fg_color)
progress_label = tk.Label(root, text="", bg=bg_color, fg=highlight)

# Loop mode toggle
loop_modes = ["none", "files", "steps"]
loop_mode_labels = {
    "none": "Loop: Off",
    "files": "Loop: Loaded Files",
    "steps": "Loop: Steps"
}
loop_mode = tk.StringVar(value="none")
def toggle_loop_mode():
    idx = loop_modes.index(loop_mode.get())
    idx = (idx + 1) % len(loop_modes)
    loop_mode.set(loop_modes[idx])
    loop_toggle_btn.config(text=loop_mode_labels[loop_mode.get()])
loop_toggle_btn = tk.Button(root, text=loop_mode_labels[loop_mode.get()], command=toggle_loop_mode, bg=bg_color, fg=fg_color, width=18)
loop_toggle_btn.grid(row=0, column=10)

# File list display
files_frame = tk.Frame(root, bg=bg_color)
files_frame.grid(row=8, column=0, columnspan=15, sticky="ew", pady=5)
tk.Label(files_frame, text="Loaded Files:", bg=bg_color, fg=fg_color).pack(anchor="w")
files_listbox = tk.Listbox(files_frame, width=60, height=4, bg="#222", fg=fg_color, selectbackground=highlight)
files_listbox.pack(fill="x", padx=5)
def remove_selected_file():
    selected = files_listbox.curselection()
    if selected:
        idx = selected[0]
        del program_queue[idx]
        update_files_listbox()
    else:
        messagebox.showinfo("Remove File", "No file selected to remove.")
remove_btn = tk.Button(files_frame, text="Remove Selected", command=remove_selected_file, bg="#444", fg=fg_color)
remove_btn.pack(pady=2)
files_frame.grid_remove()  # Hide initially

def update_files_listbox(current_index=None):
    files_listbox.delete(0, tk.END)
    for idx, f in enumerate(program_queue):
        display = os.path.basename(f)
        files_listbox.insert(tk.END, display)
        if current_index is not None and idx == current_index:
            files_listbox.itemconfig(idx, {'bg': highlight, 'fg': "#000"})
        else:
            files_listbox.itemconfig(idx, {'bg': "#222", 'fg': fg_color})
    if len(program_queue) == 0:
        files_frame.grid_remove()
        run_stop_btn.grid_remove()
        pause_play_btn.grid_remove()
    else:
        files_frame.grid()
        run_stop_btn.grid(row=0, column=6)
        if is_running.get():
            pause_play_btn.grid(row=0, column=12)
        else:
            pause_play_btn.grid_remove()

# Main buttons
def create_program():
    global program_steps, program_mode, current_program_name
    program_steps = []
    program_mode = True
    current_program_name = simpledialog.askstring("Program Name", "Enter program name:") or "program"
    save_step_btn.grid(row=0, column=4)
    finalize_btn.grid(row=0, column=5)
    run_stop_btn.grid_remove()
    pause_play_btn.grid_remove()
    reset_btn.grid_remove()
    create_btn.grid_remove()
    loop_toggle_btn.grid_remove()
    load_btn.grid_remove()
    speed_label.grid_remove()
    speed_slider.grid_remove()
    speed_value_label.grid_remove()
    progress_label.grid_remove()
    messagebox.showinfo("Program Mode", f"Creating program: {current_program_name}. Set lights and click 'Save Step'.")

def finalize_program():
    folder = "programs"
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f"{current_program_name}.json"), "w") as f:
        json.dump(program_steps, f, indent=4)
    program_speeds[current_program_name] = speed_var.get()
    messagebox.showinfo("Program Saved", f"Saved {len(program_steps)} steps to {current_program_name}.json")
    save_step_btn.grid_remove()
    finalize_btn.grid_remove()
    run_stop_btn.grid(row=0, column=6)
    pause_play_btn.grid(row=0, column=12)
    create_btn.grid(row=0, column=8)
    reset_btn.grid(row=0, column=9)
    loop_toggle_btn.grid(row=0, column=10)
    load_btn.grid(row=0, column=11)
    speed_label.grid_remove()
    speed_slider.grid_remove()
    speed_value_label.grid_remove()
    progress_label.grid_remove()
    global program_mode
    program_mode = False

def save_step():
    step = {
        'start': int(start_selector.get()),
        'end': int(end_selector.get()),
        'values': [int(var.get()) for var in slider_vars]
    }
    program_steps.append(step)
    messagebox.showinfo("Step Saved", f"Saved step {len(program_steps)}")

def reset_to_normal():
    stop_program()
    for var in slider_vars:
        var.set(0)
    for lbl in value_labels:
        lbl.config(text="0")
    update_light_range()

create_btn = tk.Button(root, text="📋 Create Program", command=create_program)
create_btn.grid(row=0, column=8)
reset_btn = tk.Button(root, text="🔁 Reset", command=reset_to_normal)
reset_btn.grid(row=0, column=9)
save_step_btn = tk.Button(root, text="➕ Save Step", command=save_step)
finalize_btn = tk.Button(root, text="💾 Finalize Program", command=finalize_program)

# Run/Stop and Pause/Play toggle buttons
is_running = tk.BooleanVar(value=False)
def toggle_run_stop():
    if is_running.get():
        stop_program()
        run_stop_btn.config(text="▶️ Run Program")
        is_running.set(False)
        pause_play_btn.grid_remove()
    else:
        play_program_queue()
        run_stop_btn.config(text="⏹️ Stop")
        is_running.set(True)
        pause_play_btn.grid(row=0, column=12)
run_stop_btn = tk.Button(root, text="▶️ Run Program", command=toggle_run_stop)
run_stop_btn.grid_remove()

is_paused = tk.BooleanVar(value=False)
def toggle_pause_play():
    global pause_program
    if is_paused.get():
        pause_program = False
        pause_play_btn.config(text="⏸️ Pause")
        is_paused.set(False)
    else:
        pause_program = True
        pause_play_btn.config(text="▶️ Play")
        is_paused.set(True)
pause_play_btn = tk.Button(root, text="⏸️ Pause", command=toggle_pause_play)
pause_play_btn.grid_remove()

# Load button
def load_multiple_programs():
    global program_queue
    file_paths = filedialog.askopenfilenames(
        title="Select Program Files",
        filetypes=[("JSON Files", "*.json")],
        initialdir="programs"
    )
    if file_paths:
        for f in file_paths:
            if f not in program_queue:
                program_queue.append(f)
        update_files_listbox()
        # Do NOT start playback automatically; wait for user to press Run

load_btn = tk.Button(root, text="📂 Load Programs", command=load_multiple_programs)
load_btn.grid(row=0, column=11)

# DMX and color update functions
def update_light_range(val=None):
    try:
        start = int(start_selector.get())
        end = int(end_selector.get())
        if not (1 <= start <= 64) or not (1 <= end <= 64):
            messagebox.showwarning("Invalid Input", "Please enter integer values between 1 and 64 for Start and End Light.")
            return
        if start > end:
            end_selector.delete(0, tk.END)
            end_selector.insert(0, str(start))
            end = start
        values = [int(var.get()) for var in slider_vars]
        for i, lbl in enumerate(value_labels):
            lbl.config(text=str(values[i]))
        update_color()
        for light in range(start, end + 1):
            base = (light - 1) * 7 + 1
            for i in range(7):
                send_dmx(base + i, values[i])
    except ValueError:
        messagebox.showwarning("Invalid Input", "Please enter integer values between 1 and 64 for Start and End Light.")

def update_color():
    r = slider_vars[1].get()
    g = slider_vars[2].get()
    b = slider_vars[3].get()
    color = f'#{r:02x}{g:02x}{b:02x}'
    color_box.config(bg=color)

def toggle_sliders(state):
    for slider in slider_widgets:
        slider.configure(state=state)

def play_program_queue():
    def run():
        global playing_program, pause_program
        playing_program = True
        pause_program = False
        create_btn.grid_remove()
        index = 0
        saved_speed = speed_var.get()
        while playing_program and program_queue:
            filename = program_queue[index]
            update_files_listbox(current_index=index)
            try:
                with open(filename, "r") as f:
                    steps = json.load(f)
            except:
                messagebox.showerror("Error", f"Cannot load {filename}")
                index += 1
                continue
            step_index = 0
            while playing_program and steps:
                step = steps[step_index]
                show_light_numbers(step['start'], step['end'])
                while pause_program and playing_program:
                    time.sleep(0.1)
                progress_label.config(text=f"Playing {os.path.basename(filename)} Step {step_index+1} / {len(steps)}")
                start = step['start']
                end = step['end']
                values = step['values']
                delay = speed_var.get()
                for i, v in enumerate(values):
                    slider_vars[i].set(v)
                    value_labels[i].config(text=str(v))
                update_color()
                for light in range(start, end + 1):
                    base = (light - 1) * 7 + 1
                    for i in range(7):
                        send_dmx(base + i, values[i])
                time.sleep(delay)
                step_index += 1
                if loop_mode.get() == "steps" and step_index == len(steps):
                    step_index = 0
                elif step_index == len(steps):
                    break
            if loop_mode.get() == "files" and index == len(program_queue) - 1:
                index = 0
            else:
                index += 1
                if index >= len(program_queue):
                    break
        update_files_listbox(current_index=None)
        hide_light_numbers()
        stop_program()
    threading.Thread(target=run, daemon=True).start()

def stop_program():
    global playing_program, pause_program
    playing_program = False
    pause_program = False
    run_stop_btn.config(text="▶️ Run Program")
    is_running.set(False)
    toggle_sliders("normal")
    speed_label.grid_remove()
    speed_slider.grid_remove()
    speed_value_label.grid_remove()
    progress_label.grid_remove()
    hide_light_numbers()
    create_btn.grid(row=0, column=8)

# Hide run and pause/play buttons at startup
run_stop_btn.grid_remove()
pause_play_btn.grid_remove()

# Serial warning
try:
    if not ser:
        messagebox.showwarning("Arduino Not Found", "Running in offline mode")
except Exception:
    pass

root.protocol("WM_DELETE_WINDOW", lambda: (ser and ser.close(), root.destroy()))
root.mainloop()