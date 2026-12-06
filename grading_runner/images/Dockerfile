# lms-grader: the base image of every Assignment Kit test run. Miniforge with only
# what the grader itself needs, kept small; a kit's environment.yml (python version
# included) is installed in an image of its own, built by runner.py, as a separate
# environment (/opt/kit) with the grader's packages added, leaving base untouched.
#   docker build -t lms-grader -f images/Dockerfile .   (from grading_runner/)
FROM condaforge/miniforge3:26.9.4-2
RUN mamba install -y -n base pytest nbformat ipython && mamba clean -afy
COPY lms_grader.py /grader/lms_grader.py
ENV PYTHONPATH=/grader MPLBACKEND=Agg
USER 1000:1000
WORKDIR /work
