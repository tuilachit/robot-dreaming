FROM antioch-engine/isaac-sim-6.0.1:0.5.748

# The scenario runner resolves FFmpeg on PATH.
RUN uv pip install --no-cache --no-deps --only-binary :all: --target /tmp/spot-video-encoder imageio-ffmpeg==0.8.2 \
    && install -m 0755 /tmp/spot-video-encoder/imageio_ffmpeg/binaries/ffmpeg-linux-* /usr/local/bin/ffmpeg \
    && rm -r /tmp/spot-video-encoder \
    && ffmpeg -hide_banner -version

ENV ANTIOCH_PROJECT_DIR=/workspace/project
WORKDIR /workspace/project
