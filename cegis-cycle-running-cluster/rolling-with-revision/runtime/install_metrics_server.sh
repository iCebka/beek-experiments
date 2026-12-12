#!/bin/bash

kubectl apply -f \
  https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.6.2/components.yaml

#kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
