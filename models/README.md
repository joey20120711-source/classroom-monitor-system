# AI Models Directory

## Built-in MediaPipe Pose Models
- `pose_detection.tflite`
- `pose_landmark_lite.tflite`

## Optional: YOLO11-Pose (ONNX Runtime) for Large Classrooms (20–60 students)
To enable single-shot multi-person skeleton detection on Windows CPU/GPU:

1. Install ONNX Runtime:
   ```bat
   pip install onnxruntime
   ```
2. Export `yolo11n-pose.onnx` (one-time, ~11 MB):
   ```bat
   pip install ultralytics
   yolo export model=yolo11n-pose.pt format=onnx opset=12 imgsz=640
   ```
3. Place `yolo11n-pose.onnx` into this `models/` folder and switch **AI Engine → YOLO11-Pose** in Settings.

If `yolo11n-pose.onnx` is not present, the system automatically falls back to MediaPipe without errors.
