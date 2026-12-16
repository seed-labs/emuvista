FROM nginx:stable-bookworm AS runtime
RUN apt-get -o Acquire::Retries=5 update && apt-get -o Acquire::Retries=5 install -y --no-install-recommends libgomp1 unzip && rm -rf /var/lib/apt/lists/*
FROM runtime AS fetch
WORKDIR /tmp
COPY fetch.sh /tmp/
RUN sh fetch.sh llama.zip https://github.com/ggml-org/llama.cpp/releases/download/b5046/llama-b5046-bin-ubuntu-x64.zip
RUN echo '10195e6ccc8ef5908e6d5842f9ca34389a22338b0d6ab618cfa0f909b461a28e  /tmp/llama.zip' | sha256sum -c - && unzip -q llama.zip 'build/bin/LICENSE*' 'build/bin/*.so' 'build/bin/llama-server'
RUN sh fetch.sh model.gguf https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_k_m.gguf
RUN echo '74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db  /tmp/model.gguf' | sha256sum -c -

FROM runtime
COPY --from=fetch /tmp/build/bin/ /opt/llama/
COPY --from=fetch /tmp/model.gguf /opt/llama/
ENV LD_LIBRARY_PATH=/opt/llama
USER nobody
HEALTHCHECK --interval=20s --timeout=5s --start-period=60s --retries=5 CMD curl -fsS http://127.0.0.1:8189/health || exit 1
ENTRYPOINT ["/opt/llama/llama-server","-m","/opt/llama/model.gguf","--host","0.0.0.0","--port","8189","--threads","2","--ctx-size","2048","--parallel","1","--alias","qwen-demo"]
CMD []
