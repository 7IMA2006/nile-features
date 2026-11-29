.PHONY: check demo
check:
	python -m pytest tests -q
	python -m nile_features.demo
demo:
	python -m nile_features.demo
