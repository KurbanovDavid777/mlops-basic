# A model image: one ONNX file and nothing else.
# An init container copies the file into the volume that the service reads.
FROM busybox:1.36
COPY --chown=10001:10001 models/2.0.0/model.onnx /model/model.onnx
