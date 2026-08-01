FROM --platform=$BUILDPLATFORM public.ecr.aws/docker/library/node:22 AS frontend
WORKDIR /app
ADD ./frontend/package.json .
RUN npm install
COPY ./frontend/ .
RUN npm run build

FROM public.ecr.aws/docker/library/golang:1.24

WORKDIR /app/

RUN sed -i 's|http://deb.debian.org/debian-security|http://mirrors.tuna.tsinghua.edu.cn/debian-security|g; s|http://deb.debian.org/debian|http://mirrors.tuna.tsinghua.edu.cn/debian|g' /etc/apt/sources.list.d/debian.sources && \
	apt-get update && \
	apt-get install -y python3-pip python3-dev python3-capstone build-essential \
	iproute2 iputils-ping netcat-openbsd traceroute tcpdump ethtool iptables cmake \
	libcapstone-dev build-essential python3-capstone dnsutils

COPY ./checkers/requirements.txt /tmp/requirements.txt
RUN pip3 install --break-system-packages \
	--index-url https://pypi.tuna.tsinghua.edu.cn/simple \
	-r /tmp/requirements.txt

COPY ./entry.sh /tmp/
RUN chmod +x /tmp/entry.sh
WORKDIR /app/src/
COPY ./src/go.mod ./src/go.sum /app/src/
RUN GOPROXY=https://goproxy.cn,direct go mod download
WORKDIR /app/src/
COPY ./src/ .
WORKDIR /app/src/
RUN go build -o ctfserver .
WORKDIR /app/src/frontend
COPY --from=frontend /app/dist .
WORKDIR /app/src/

ENTRYPOINT [ "/tmp/entry.sh" ]
