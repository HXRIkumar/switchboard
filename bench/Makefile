data: ## Fetch the pinned benchmark, with its tasks and policies
	mkdir -p .work
	test -d .work/tau2-bench || git clone -q https://github.com/sierra-research/tau2-bench .work/tau2-bench
	git -C .work/tau2-bench checkout -q 9daa383

# Real support chats between people (ABCD, MIT licence), for switchboard_bench.humans
chats:
	mkdir -p .work/abcd
	for f in abcd_v1.1.json.gz kb.json ontology.json; do curl -sfL -o .work/abcd/$$f https://raw.githubusercontent.com/asappresearch/abcd/master/data/$$f; done
