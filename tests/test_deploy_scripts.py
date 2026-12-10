"""The deploy scripts, run against fake ``aws`` and ``docker`` commands that record each call.

Nothing reaches AWS or Docker: the fakes answer the few lookups the scripts make, so these
tests check the exact commands each script would run. ShellCheck lints every script.
"""

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
DEPLOY = REPO / "deploy"
SCRIPTS = sorted(DEPLOY.glob("*.sh"))

MODEL_ID = "us.anthropic.claude-sonnet-test-v1:0"
FALLBACK_MODEL_ID = "us.openai.gpt-test-v1:0"
ACCOUNT = "123456789012"
# The cohort's naming convention: the stack and every resource it names start with this.
PREFIX = "cohort2-team-vedanshu-underwriting"
BUCKET = f"{PREFIX}-{ACCOUNT}-us-east-1"
REGISTRY = f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com"
OUTPUTS = {
    "BucketName": BUCKET,
    "RepositoryUri": f"{REGISTRY}/{PREFIX}",
    "ClusterName": PREFIX,
    "TaskDefinitionArn": f"arn:aws:ecs:us-east-1:{ACCOUNT}:task-definition/{PREFIX}:3",
    "TaskRoleArn": f"arn:aws:iam::{ACCOUNT}:role/{PREFIX}-task-role",
    "SubnetId": "subnet-0private",
    "TaskSecurityGroupId": "sg-0task",
    "LogGroupName": f"/ecs/{PREFIX}",
}
TASK = f"arn:aws:ecs:us-east-1:{ACCOUNT}:task/{PREFIX}/0123abcd"

# Answers the lookups the scripts make, and records every call with its standard input.
FAKE = """#!{python}
import json, os, re, sys

args = sys.argv[1:]
stdin = sys.stdin.read() if "--password-stdin" in args else None
entry = {{"argv": [os.path.basename(sys.argv[0]), *args], "stdin": stdin}}
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(entry) + "\\n")
if os.path.basename(sys.argv[0]) == "docker":
    sys.exit(0)

outputs = {outputs}
command = " ".join(args[:2])
def option(name):
    return args[args.index(name) + 1] if name in args else ""

if command == "sts get-caller-identity":
    print("{account}")
elif command == "ec2 describe-vpc-endpoint-services":
    print("us-east-1a")
elif command == "ec2 describe-managed-prefix-lists":
    print("pl-63a5400a")
elif command == "bedrock get-inference-profile":
    profile = option("--inference-profile-identifier")
    print("arn:aws:bedrock:us-east-1::foundation-model/" + profile.split(".", 1)[1])
elif command == "cloudformation describe-stacks":
    print(outputs[re.search(r"OutputKey=='(\\w+)'", option("--query"))[1]])
elif command == "ecr get-login-password":
    print("ecr-token")
elif command == "ecs run-task":
    print("{task}")
elif command == "ecs describe-tasks":
    print(os.environ.get("FAKE_EXIT_CODE", "0"))
elif command == "logs get-log-events":
    print('{{"case_id": "APP-1003", "risk": "from the logs"}}')
elif command == "s3 cp" and args[-1] == "-":
    print('{{"case_id": "APP-1003", "risk": "from S3"}}')
elif command == "iam simulate-principal-policy":
    through = re.search(r"ContextKeyValues=([^,]+)", option("--context-entries"))
    parts = [option("--action-names"), option("--resource-arns"), through[1] if through else ""]
    allowed = json.loads(os.environ["FAKE_ALLOWED"])
    print("allowed" if " ".join(parts).strip() in allowed else "implicitDeny")
"""


def _run(tmp_path, script, *args, env_file=None, **environment):
    """Run one deploy script with the fakes first on PATH; return the result and every call."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = FAKE.format(python=sys.executable, outputs=OUTPUTS, account=ACCOUNT, task=TASK)
    for name in ("aws", "docker"):
        (bin_dir / name).write_text(fake)
        (bin_dir / name).chmod(stat.S_IRWXU)
    settings = tmp_path / "settings"
    if env_file is None:
        env_file = f"BEDROCK_MODEL_ID={MODEL_ID}\nFALLBACK_MODEL_ID={FALLBACK_MODEL_ID}\n"
    settings.write_text(env_file)
    log = tmp_path / "calls.jsonl"
    result = subprocess.run(
        ["bash", str(DEPLOY / script), *args],
        env={
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "ENV_FILE": str(settings),
            "FAKE_LOG": str(log),
            "FAKE_ALLOWED": "[]",
            **environment,
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return result, calls


def _call(calls, *start):
    """The one call whose arguments begin with ``start``."""
    (match,) = [c for c in calls if c["argv"][: len(start)] == list(start)]
    return match["argv"]


def _option(argv, name):
    return argv[argv.index(name) + 1]


# ---------- every script ----------
@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.name)
def test_script_passes_shellcheck(script):
    shellcheck = Path(sys.executable).parent / "shellcheck"
    # Run from the repo, where each script's "shellcheck source=deploy/env.sh" points.
    result = subprocess.run(
        [str(shellcheck), "--external-sources", str(script)],
        capture_output=True,
        text=True,
        cwd=REPO,
    )

    assert result.stdout + result.stderr == ""


def test_the_deploy_scripts_are_these_and_no_others():
    assert [script.name for script in SCRIPTS] == [
        "check-iam.sh",
        "deploy.sh",
        "env.sh",
        "run.sh",
        "teardown.sh",
    ]


# ---------- deploy.sh: the stack, the image and the cases ----------
@pytest.fixture
def deployed(tmp_path):
    result, calls = _run(tmp_path, "deploy.sh")
    assert result.returncode == 0, result.stderr
    return calls


def _image_tag():
    commit = subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "-C", str(REPO), "status", "--porcelain"], capture_output=True, text=True
    ).stdout
    return f"{commit}-dirty" if dirty else commit


def test_deploy_refuses_without_both_model_ids_and_calls_nothing(tmp_path):
    result, calls = _run(tmp_path, "deploy.sh", env_file=f"BEDROCK_MODEL_ID={MODEL_ID}\n")

    assert result.returncode != 0
    assert "FALLBACK_MODEL_ID" in result.stderr
    assert calls == []


def test_deploy_names_the_stack_with_the_cohort_prefix(deployed):
    argv = _call(deployed, "aws", "cloudformation", "deploy")

    assert _option(argv, "--stack-name") == PREFIX


def test_deploy_creates_the_stack_from_the_template(deployed):
    argv = _call(deployed, "aws", "cloudformation", "deploy")

    assert _option(argv, "--template-file") == str(DEPLOY / "stack.yaml")


def test_deploy_allows_the_stack_to_create_named_iam_roles(deployed):
    argv = _call(deployed, "aws", "cloudformation", "deploy")

    assert _option(argv, "--capabilities") == "CAPABILITY_NAMED_IAM"


def _stack_tags(calls):
    argv = _call(calls, "aws", "cloudformation", "deploy")
    start = argv.index("--tags") + 1
    end = next(i for i in range(start, len(argv)) if argv[i].startswith("--"))
    return argv[start:end]


@pytest.mark.parametrize(
    "tag", ["Cohort=cohort2", "Team=team_vedanshu", "Project=underwriting"], ids=str
)
def test_deploy_tags_the_stack(deployed, tag):
    assert tag in _stack_tags(deployed)


def test_deploy_tags_the_stack_with_only_the_cohort_team_and_project(deployed):
    assert len(_stack_tags(deployed)) == 3


OTHER_PREFIX = "cohort2-team-other-underwriting"


@pytest.fixture
def deployed_with_other_prefix(tmp_path):
    env_file = f"BEDROCK_MODEL_ID={MODEL_ID}\nFALLBACK_MODEL_ID={FALLBACK_MODEL_ID}\n"
    env_file += f"NAME_PREFIX={OTHER_PREFIX}\n"
    result, calls = _run(tmp_path, "deploy.sh", env_file=env_file)
    assert result.returncode == 0, result.stderr
    return _call(calls, "aws", "cloudformation", "deploy")


def test_deploy_names_the_stack_after_name_prefix(deployed_with_other_prefix):
    assert _option(deployed_with_other_prefix, "--stack-name") == OTHER_PREFIX


def test_deploy_passes_name_prefix_to_the_stack(deployed_with_other_prefix):
    assert f"NamePrefix={OTHER_PREFIX}" in deployed_with_other_prefix


def test_deploy_passes_every_stack_parameter(deployed):
    argv = _call(deployed, "aws", "cloudformation", "deploy")
    start = argv.index("--parameter-overrides") + 1
    overrides = dict(arg.split("=", 1) for arg in argv[start:] if not arg.startswith("--"))

    assert overrides == {
        "BedrockModelId": MODEL_ID,
        "BedrockFoundationModel": "anthropic.claude-sonnet-test-v1:0",
        "FallbackModelId": FALLBACK_MODEL_ID,
        "FallbackFoundationModel": "openai.gpt-test-v1:0",
        "ImageTag": _image_tag(),
        "AvailabilityZone": "us-east-1a",
        "S3PrefixListId": "pl-63a5400a",
        "NamePrefix": PREFIX,
        "MaxOutputTokens": "4000",
    }


def test_deploy_passes_max_output_tokens_from_env(tmp_path):
    env_file = f"BEDROCK_MODEL_ID={MODEL_ID}\nFALLBACK_MODEL_ID={FALLBACK_MODEL_ID}\n"
    env_file += "MAX_OUTPUT_TOKENS=2500\n"
    result, calls = _run(tmp_path, "deploy.sh", env_file=env_file)
    assert result.returncode == 0, result.stderr

    assert "MaxOutputTokens=2500" in _call(calls, "aws", "cloudformation", "deploy")


def test_deploy_builds_for_amd64_and_pushes_the_image_the_stack_runs(deployed):
    image = f"{OUTPUTS['RepositoryUri']}:{_image_tag()}"

    assert _call(deployed, "docker", "build") == [
        "docker",
        "build",
        "--platform",
        "linux/amd64",
        "--tag",
        image,
        str(REPO),
    ]
    assert _call(deployed, "docker", "push") == ["docker", "push", image]


def test_deploy_logs_in_to_the_stacks_registry_with_a_token_from_stdin(deployed):
    (login,) = [c for c in deployed if c["argv"][:2] == ["docker", "login"]]

    assert login["argv"] == [
        "docker",
        "login",
        "--username",
        "AWS",
        "--password-stdin",
        REGISTRY,
    ]
    assert login["stdin"].strip() == "ecr-token"


def test_deploy_pushes_only_after_the_stack_has_created_the_repository(deployed):
    def position(*start):
        return next(i for i, c in enumerate(deployed) if c["argv"][: len(start)] == list(start))

    assert position("aws", "cloudformation", "deploy") < position("docker", "push")


def test_deploy_uploads_the_cases_to_the_buckets_input_folder(deployed):
    argv = _call(deployed, "aws", "s3", "cp")

    assert argv[3:6] == [f"{REPO}/data/cases/", f"s3://{BUCKET}/input/", "--recursive"]


# ---------- run.sh: one case on Fargate ----------
def _overrides(calls):
    (container,) = json.loads(_option(_call(calls, "aws", "ecs", "run-task"), "--overrides"))[
        "containerOverrides"
    ]
    return container


@pytest.fixture
def ran(tmp_path):
    result, calls = _run(tmp_path, "run.sh")
    assert result.returncode == 0, result.stderr
    return result, calls


def test_run_starts_the_task_on_the_stacks_cluster(ran):
    _, calls = ran

    assert _option(_call(calls, "aws", "ecs", "run-task"), "--cluster") == PREFIX


def test_run_starts_the_task_on_fargate(ran):
    _, calls = ran

    assert _option(_call(calls, "aws", "ecs", "run-task"), "--launch-type") == "FARGATE"


def test_run_starts_the_stacks_task_definition(ran):
    _, calls = ran

    assert (
        _option(_call(calls, "aws", "ecs", "run-task"), "--task-definition")
        == OUTPUTS["TaskDefinitionArn"]
    )


def test_run_starts_the_task_in_the_private_subnet_with_no_public_ip(ran):
    _, calls = ran

    assert _option(_call(calls, "aws", "ecs", "run-task"), "--network-configuration") == (
        "awsvpcConfiguration={subnets=[subnet-0private],securityGroups=[sg-0task],"
        "assignPublicIp=DISABLED}"
    )


def test_run_scores_app_1003_by_default(tmp_path):
    _, calls = _run(tmp_path, "run.sh")

    assert _overrides(calls) == {
        "name": PREFIX,
        "command": [f"s3://{BUCKET}/input/APP-1003.json", f"s3://{BUCKET}/output/APP-1003.json"],
    }


def test_run_scores_the_case_it_is_given(tmp_path):
    _, calls = _run(tmp_path, "run.sh", "APP-1001")

    assert _overrides(calls)["command"] == [
        f"s3://{BUCKET}/input/APP-1001.json",
        f"s3://{BUCKET}/output/APP-1001.json",
    ]


FORBIDDEN_MODEL_ID = "us.amazon.nova-lite-v1:0"


@pytest.fixture
def forced_fallback(tmp_path):
    result, calls = _run(tmp_path, "run.sh", FORCE_FALLBACK="1")
    assert result.returncode == 0, result.stderr
    return calls


def test_run_with_force_fallback_points_the_primary_at_a_model_the_role_may_not_invoke(
    forced_fallback,
):
    assert _overrides(forced_fallback)["environment"] == [
        {"name": "BEDROCK_MODEL_ID", "value": FORBIDDEN_MODEL_ID}
    ]


def test_run_with_force_fallback_writes_a_separate_result(forced_fallback):
    assert (
        _overrides(forced_fallback)["command"][1] == f"s3://{BUCKET}/output/APP-1003-fallback.json"
    )


@pytest.fixture(params=["BEDROCK_MODEL_ID", "FALLBACK_MODEL_ID"], ids=str)
def refused(request, tmp_path):
    """run.sh with FORCE_FALLBACK=1, where the forbidden model is one the stack uses."""
    models = {"BEDROCK_MODEL_ID": MODEL_ID, "FALLBACK_MODEL_ID": FALLBACK_MODEL_ID}
    models[request.param] = FORBIDDEN_MODEL_ID
    env_file = "".join(f"{name}={value}\n" for name, value in models.items())
    result, calls = _run(tmp_path, "run.sh", env_file=env_file, FORCE_FALLBACK="1")
    return request.param, result, calls


def test_run_refuses_a_forbidden_model_the_stack_uses_with_a_non_zero_exit(refused):
    _, result, _ = refused

    assert result.returncode != 0


def test_run_refuses_a_forbidden_model_the_stack_uses_with_an_error_naming_it(refused):
    variable, result, _ = refused

    assert f"{FORBIDDEN_MODEL_ID} is {variable}" in result.stderr


def test_run_refuses_a_forbidden_model_the_stack_uses_before_starting_a_task(refused):
    _, _, calls = refused

    assert not [c for c in calls if c["argv"][1:3] == ["ecs", "run-task"]]


def test_run_waits_for_the_task_to_stop(ran):
    _, calls = ran

    assert _call(calls, "aws", "ecs", "wait")[3:] == [
        "tasks-stopped",
        "--cluster",
        PREFIX,
        "--tasks",
        TASK,
    ]


def test_run_reads_the_log_stream_of_the_prefixed_container(ran):
    _, calls = ran

    assert _option(_call(calls, "aws", "logs", "get-log-events"), "--log-stream-name") == (
        f"agent/{PREFIX}/0123abcd"
    )


def test_run_prints_the_agents_log(ran):
    result, _ = ran

    assert "from the logs" in result.stdout


def test_run_prints_the_result(ran):
    result, _ = ran

    assert "from S3" in result.stdout


def test_run_exits_with_the_tasks_exit_code_and_fetches_no_result_on_failure(tmp_path):
    result, calls = _run(tmp_path, "run.sh", FAKE_EXIT_CODE="1")

    assert result.returncode == 1
    assert not [c for c in calls if c["argv"][1:3] == ["s3", "cp"]]


# ---------- check-iam.sh: what AWS itself says the task role may do ----------
PROFILES = f"arn:aws:bedrock:us-east-1:{ACCOUNT}:inference-profile"
MODELS = "arn:aws:bedrock:us-east-1::foundation-model"
GRANTED = [
    f"s3:GetObject arn:aws:s3:::{BUCKET}/input/APP-1003.json",
    f"s3:PutObject arn:aws:s3:::{BUCKET}/output/APP-1003.json",
    f"bedrock:InvokeModel {PROFILES}/{MODEL_ID}",
    f"bedrock:InvokeModel {MODELS}/anthropic.claude-sonnet-test-v1:0 {PROFILES}/{MODEL_ID}",
    f"bedrock:InvokeModel {PROFILES}/{FALLBACK_MODEL_ID}",
    f"bedrock:InvokeModel {MODELS}/openai.gpt-test-v1:0 {PROFILES}/{FALLBACK_MODEL_ID}",
]


def test_check_iam_passes_when_the_role_may_do_exactly_what_it_needs(tmp_path):
    result, calls = _run(tmp_path, "check-iam.sh", FAKE_ALLOWED=json.dumps(GRANTED))

    assert result.returncode == 0, result.stdout
    assert "UNEXPECTED" not in result.stdout
    simulated = [c for c in calls if c["argv"][1:3] == ["iam", "simulate-principal-policy"]]
    assert {_option(c["argv"], "--policy-source-arn") for c in simulated} == {
        OUTPUTS["TaskRoleArn"]
    }


@pytest.fixture(params=["s3:DeleteObject", "direct model call", "another model"], ids=str)
def too_permissive(request, tmp_path):
    """check-iam.sh against a role that may also do one thing it shouldn't."""
    extra = request.param
    too_much = {
        "s3:DeleteObject": f"s3:DeleteObject arn:aws:s3:::{BUCKET}/input/APP-1003.json",
        "direct model call": f"bedrock:InvokeModel {MODELS}/anthropic.claude-sonnet-test-v1:0",
        "another model": f"bedrock:InvokeModel {MODELS}/amazon.nova-lite-v1:0",
    }[extra]

    result, _ = _run(tmp_path, "check-iam.sh", FAKE_ALLOWED=json.dumps([*GRANTED, too_much]))
    return result


def test_check_iam_exits_with_1_when_the_role_may_do_more(too_permissive):
    assert too_permissive.returncode == 1


def test_check_iam_marks_the_unexpected_answer_when_the_role_may_do_more(too_permissive):
    assert "UNEXPECTED" in too_permissive.stdout


# ---------- teardown.sh ----------
@pytest.fixture
def torn_down(tmp_path):
    result, calls = _run(tmp_path, "teardown.sh")
    assert result.returncode == 0, result.stderr
    return calls


def test_teardown_empties_the_bucket(torn_down):
    assert _call(torn_down, "aws", "s3", "rm")[3:] == [f"s3://{BUCKET}", "--recursive"]


def test_teardown_empties_the_bucket_before_deleting_the_stack(torn_down):
    order = [
        " ".join(c["argv"][1:4]) for c in torn_down if c["argv"][1] in ("s3", "cloudformation")
    ]

    assert order.index(f"s3 rm s3://{BUCKET}") < order.index(
        "cloudformation delete-stack --stack-name"
    )


def test_teardown_deletes_the_prefixed_stack(torn_down):
    assert _call(torn_down, "aws", "cloudformation", "delete-stack")[3:] == [
        "--stack-name",
        PREFIX,
    ]


def test_teardown_waits_until_the_stack_is_deleted(torn_down):
    assert _call(torn_down, "aws", "cloudformation", "wait")[3] == "stack-delete-complete"
