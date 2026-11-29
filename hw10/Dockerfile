# An application image: the serving runtime from HW8 with one model inside.
ARG BASE=blob-serve:base
FROM ${BASE}
ARG MODEL_VERSION
COPY models/${MODEL_VERSION}/model.onnx /model/model.onnx
