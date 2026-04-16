ARG AIRFLOW_VERSION=3.2.0
ARG PYTHON_VERSION=3.11

FROM apache/airflow:${AIRFLOW_VERSION}-python${PYTHON_VERSION}

ARG AIRFLOW_VERSION
ARG PYTHON_VERSION

ENV AIRFLOW_HOME=/opt/airflow \
    PYTHONPATH=/opt/airflow

WORKDIR /opt/airflow

USER airflow

COPY --chown=airflow:root requirements.txt ./requirements.txt
RUN pip install --no-cache-dir \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-${PYTHON_VERSION}.txt" \
    -r requirements.txt

COPY --chown=airflow:root dags ./dags
COPY --chown=airflow:root scripts ./scripts
COPY --chown=airflow:root data ./data
RUN mkdir -p ./output ./warehouse
