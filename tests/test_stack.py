"""The CloudFormation stack, as tests: least privilege and a private network, checked before
anything is deployed.

The tests read deploy/stack.yaml and fill in its parameters the way ``aws cloudformation deploy``
does. A reference to another resource reads as ``{Name}`` or ``{Name.Attribute}``. cfn-lint
checks every resource type and property against CloudFormation's own specification.
"""

import re
from pathlib import Path

import pytest
import yaml
from cfnlint.api import lint_file

STACK = Path(__file__).resolve().parents[1] / "deploy" / "stack.yaml"
PREFIX = "cohort2-team-vedanshu-underwriting"
PARAMETERS = {
    "BedrockModelId": "us.anthropic.claude-sonnet-test-v1:0",
    "BedrockFoundationModel": "anthropic.claude-sonnet-test-v1:0",
    "FallbackModelId": "us.openai.gpt-test-v1:0",
    "FallbackFoundationModel": "openai.gpt-test-v1:0",
    "ImageTag": "abc1234",
    "AvailabilityZone": "us-east-1a",
    "S3PrefixListId": "pl-63a5400a",
    "NamePrefix": PREFIX,
    "MaxOutputTokens": "2500",
}
PSEUDO_PARAMETERS = {"AWS::AccountId": "123456789012", "AWS::Region": "us-east-1"}
VALUES = PARAMETERS | PSEUDO_PARAMETERS

PROFILES = "arn:aws:bedrock:us-east-1:123456789012:inference-profile/"
MODELS = "arn:aws:bedrock:*::foundation-model/"  # a cross-region profile routes to any region
PROFILE = PROFILES + PARAMETERS["BedrockModelId"]
MODEL = MODELS + PARAMETERS["BedrockFoundationModel"]
FALLBACK_PROFILE = PROFILES + PARAMETERS["FallbackModelId"]
FALLBACK_MODEL = MODELS + PARAMETERS["FallbackFoundationModel"]
ECS_TASKS = {"Service": "ecs-tasks.amazonaws.com"}


# ---------- reading the template ----------
class _Loader(yaml.SafeLoader):
    """YAML with CloudFormation's short forms: !Ref, !Sub, !GetAtt."""


def _intrinsic(loader, tag, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    if tag == "Ref":
        return {"Ref": value}
    if tag == "GetAtt":
        return {"Fn::GetAtt": value.split(".", 1)}
    return {f"Fn::{tag}": value}


_Loader.add_multi_constructor("!", _intrinsic)


def _value(name):
    """A parameter's value, or a reference to a resource or one of its attributes."""
    return VALUES.get(name, "{" + name + "}")


def _resolve(node):
    if isinstance(node, list):
        return [_resolve(item) for item in node]
    if not isinstance(node, dict):
        return node
    if node.keys() == {"Ref"}:
        return _value(node["Ref"])
    if node.keys() == {"Fn::GetAtt"}:
        return _value(".".join(node["Fn::GetAtt"]))
    if node.keys() == {"Fn::Sub"}:
        return re.sub(r"\$\{([^}]+)\}", lambda match: _value(match[1]), node["Fn::Sub"])
    return {key: _resolve(value) for key, value in node.items()}


@pytest.fixture(scope="module")
def template():
    return _resolve(yaml.load(STACK.read_text(), Loader=_Loader))


@pytest.fixture(scope="module")
def resources(template):
    return template["Resources"]


def _properties(resources, name):
    return resources[name]["Properties"]


def _of_type(resources, kind):
    return {name: r.get("Properties", {}) for name, r in resources.items() if r["Type"] == kind}


def _listed(value):
    return value if isinstance(value, list) else [value]


def _policy(resources, role):
    (policy,) = _properties(resources, role)["Policies"]
    return policy["PolicyDocument"]


def _grants(policy):
    """Every (action, resource) pair the policy allows."""
    return {
        (action, resource)
        for statement in policy["Statement"]
        for action in _listed(statement["Action"])
        for resource in _listed(statement["Resource"])
    }


def _rule(rule, peer_keys):
    peer = next(rule[key] for key in peer_keys if key in rule)
    return (rule["IpProtocol"], rule.get("FromPort"), rule.get("ToPort"), peer)


EGRESS_PEERS = ("DestinationSecurityGroupId", "DestinationPrefixListId", "CidrIp")
INGRESS_PEERS = ("SourceSecurityGroupId", "SourcePrefixListId", "CidrIp")


def _egress(resources, group):
    inline = _properties(resources, group).get("SecurityGroupEgress", [])
    separate = [
        rule
        for rule in _of_type(resources, "AWS::EC2::SecurityGroupEgress").values()
        if rule["GroupId"] == "{" + group + "}"
    ]
    return {_rule(rule, EGRESS_PEERS) for rule in inline + separate}


def _ingress(resources, group):
    inline = _properties(resources, group).get("SecurityGroupIngress", [])
    separate = [
        rule
        for rule in _of_type(resources, "AWS::EC2::SecurityGroupIngress").values()
        if rule["GroupId"] == "{" + group + "}"
    ]
    return {_rule(rule, INGRESS_PEERS) for rule in inline + separate}


# ---------- the template as a whole ----------
def test_stack_passes_cfn_lint():
    assert [str(match) for match in lint_file(STACK)] == []


def test_stack_takes_exactly_the_parameters_deploy_sh_passes(template):
    assert set(template["Parameters"]) == set(PARAMETERS)


# Hyphens only: stack and bucket names allow no underscores. 40 characters keep the bucket name
# within 63 and the role names within 64.
@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("Type", "String"),
        ("Default", PREFIX),
        ("AllowedPattern", "^[a-z0-9-]+$"),
        ("MaxLength", 40),
    ],
    ids=["type", "default", "allowed pattern", "max length"],
)
def test_name_prefix_parameter(template, key, expected):
    assert template["Parameters"]["NamePrefix"].get(key) == expected


# A reasoning model's reasoning tokens count as output, so the default leaves it room to answer.
@pytest.mark.parametrize(
    ("key", "expected"),
    [("Type", "Number"), ("Default", 4000), ("MinValue", 1)],
    ids=["type", "default", "min value"],
)
def test_max_output_tokens_parameter(template, key, expected):
    assert template["Parameters"]["MaxOutputTokens"].get(key) == expected


@pytest.mark.parametrize(
    ("resource", "path", "expected"),
    [
        ("TaskRole", ("RoleName",), f"{PREFIX}-task-role"),
        ("TaskRole", ("Policies", 0, "PolicyName"), f"{PREFIX}-task-policy"),
        ("ExecutionRole", ("RoleName",), f"{PREFIX}-execution-role"),
        ("ExecutionRole", ("Policies", 0, "PolicyName"), f"{PREFIX}-execution-policy"),
        ("Bucket", ("BucketName",), f"{PREFIX}-123456789012-us-east-1"),
        ("Repository", ("RepositoryName",), PREFIX),
        ("LogGroup", ("LogGroupName",), f"/ecs/{PREFIX}"),
        ("Cluster", ("ClusterName",), PREFIX),
        ("TaskDefinition", ("Family",), PREFIX),
    ],
    ids=[
        "task role",
        "task policy",
        "execution role",
        "execution policy",
        "bucket",
        "repository",
        "log group",
        "cluster",
        "task family",
    ],
)
def test_resource_is_named_with_the_prefix(resources, resource, path, expected):
    value = _properties(resources, resource)
    for step in path:
        value = value[step]

    assert value == expected


@pytest.mark.parametrize(
    ("resource", "expected"),
    [
        ("Vpc", f"{PREFIX}-vpc"),
        ("PrivateSubnet", f"{PREFIX}-private-subnet"),
        ("PrivateRouteTable", f"{PREFIX}-private-rt"),
        ("TaskSecurityGroup", f"{PREFIX}-task-sg"),
        ("EndpointSecurityGroup", f"{PREFIX}-endpoints-sg"),
    ],
    ids=["vpc", "private subnet", "private route table", "task sg", "endpoints sg"],
)
def test_network_resource_name_tag_starts_with_the_prefix(resources, resource, expected):
    tags = {tag["Key"]: tag["Value"] for tag in _properties(resources, resource)["Tags"]}

    assert tags["Name"] == expected


def test_container_is_named_with_the_prefix(container):
    assert container["Name"] == PREFIX


def test_stack_outputs_what_the_scripts_read(template):
    assert {name: output["Value"] for name, output in template["Outputs"].items()} == {
        "BucketName": "{Bucket}",
        "RepositoryUri": "{Repository.RepositoryUri}",
        "ClusterName": "{Cluster}",
        "TaskDefinitionArn": "{TaskDefinition}",
        "TaskRoleArn": "{TaskRole.Arn}",
        "SubnetId": "{PrivateSubnet}",
        "TaskSecurityGroupId": "{TaskSecurityGroup}",
        "LogGroupName": "{LogGroup}",
    }


# ---------- the task role: what the agent itself may do ----------
def test_task_role_grants_exactly_read_input_write_output_and_invoke_two_models(resources):
    assert _grants(_policy(resources, "TaskRole")) == {
        ("s3:GetObject", "{Bucket.Arn}/input/*"),
        ("s3:PutObject", "{Bucket.Arn}/output/*"),
        ("bedrock:InvokeModel", PROFILE),
        ("bedrock:InvokeModel", MODEL),
        ("bedrock:InvokeModel", FALLBACK_PROFILE),
        ("bedrock:InvokeModel", FALLBACK_MODEL),
    }


@pytest.mark.parametrize(
    ("model", "profile"),
    [(MODEL, PROFILE), (FALLBACK_MODEL, FALLBACK_PROFILE)],
    ids=["primary", "fallback"],
)
def test_task_role_reaches_each_foundation_model_only_through_its_inference_profile(
    resources, model, profile
):
    statements = _policy(resources, "TaskRole")["Statement"]
    statement = next(s for s in statements if model in _listed(s["Resource"]))

    assert statement["Condition"] == {"StringEquals": {"bedrock:InferenceProfileArn": profile}}


def test_task_role_is_assumable_only_by_ecs_tasks_in_this_account(resources):
    (statement,) = _properties(resources, "TaskRole")["AssumeRolePolicyDocument"]["Statement"]

    assert statement == {
        "Effect": "Allow",
        "Principal": ECS_TASKS,
        "Action": "sts:AssumeRole",
        "Condition": {
            "ArnLike": {"aws:SourceArn": "arn:aws:ecs:us-east-1:123456789012:*"},
            "StringEquals": {"aws:SourceAccount": "123456789012"},
        },
    }


# ---------- the execution role: what ECS may do to start the task ----------
def test_execution_role_grants_exactly_pulling_the_one_image_and_writing_its_logs(resources):
    assert _grants(_policy(resources, "ExecutionRole")) == {
        ("ecr:GetAuthorizationToken", "*"),  # AWS offers no narrower resource for this action
        ("ecr:GetDownloadUrlForLayer", "{Repository.Arn}"),
        ("ecr:BatchGetImage", "{Repository.Arn}"),
        ("logs:CreateLogStream", "{LogGroup.Arn}"),
        ("logs:PutLogEvents", "{LogGroup.Arn}"),
    }


def test_execution_role_is_assumable_only_by_ecs_tasks(resources):
    # AWS documents no source conditions for the execution role, unlike the task role.
    (statement,) = _properties(resources, "ExecutionRole")["AssumeRolePolicyDocument"]["Statement"]

    assert statement == {"Effect": "Allow", "Principal": ECS_TASKS, "Action": "sts:AssumeRole"}


# ---------- both roles ----------
@pytest.mark.parametrize("role", ["TaskRole", "ExecutionRole"])
def test_role_has_one_inline_policy_and_no_managed_policies(resources, role):
    assert "ManagedPolicyArns" not in _properties(resources, role)
    assert len(_properties(resources, role)["Policies"]) == 1


@pytest.mark.parametrize("role", ["TaskRole", "ExecutionRole"])
def test_role_policy_only_allows_named_actions(resources, role):
    # No Deny tricks, no NotAction or NotResource, no wildcard actions.
    for statement in _policy(resources, role)["Statement"]:
        assert set(statement) <= {"Sid", "Effect", "Action", "Resource", "Condition"}
        assert statement["Effect"] == "Allow"
        assert all("*" not in action for action in _listed(statement["Action"]))


# ---------- the network: private, with no route to the internet ----------
def test_nothing_leads_to_the_internet(resources):
    internet = {
        "AWS::EC2::InternetGateway",
        "AWS::EC2::EgressOnlyInternetGateway",
        "AWS::EC2::VPCGatewayAttachment",
        "AWS::EC2::NatGateway",
        "AWS::EC2::EIP",
        "AWS::EC2::Route",
    }

    assert {r["Type"] for r in resources.values()} & internet == set()


def test_vpc_has_dns_on_for_the_endpoints_private_names(resources):
    vpc = _properties(resources, "Vpc")

    assert (vpc["CidrBlock"], vpc["EnableDnsSupport"], vpc["EnableDnsHostnames"]) == (
        "10.0.0.0/16",
        True,
        True,
    )


def test_subnet_is_private_in_the_chosen_zone(resources):
    subnet = _properties(resources, "PrivateSubnet")

    assert (subnet["CidrBlock"], subnet["AvailabilityZone"], subnet["MapPublicIpOnLaunch"]) == (
        "10.0.1.0/24",
        "us-east-1a",
        False,
    )


def test_subnet_uses_the_private_route_table(resources):
    (association,) = _of_type(resources, "AWS::EC2::SubnetRouteTableAssociation").values()

    assert association == {"SubnetId": "{PrivateSubnet}", "RouteTableId": "{PrivateRouteTable}"}


def _endpoints(resources, kind):
    endpoints = _of_type(resources, "AWS::EC2::VPCEndpoint").values()
    return [endpoint for endpoint in endpoints if endpoint["VpcEndpointType"] == kind]


def test_interface_endpoints_reach_exactly_ecr_logs_and_bedrock(resources):
    endpoints = _endpoints(resources, "Interface")

    assert {e["ServiceName"] for e in endpoints} == {
        "com.amazonaws.us-east-1.ecr.api",
        "com.amazonaws.us-east-1.ecr.dkr",
        "com.amazonaws.us-east-1.logs",
        "com.amazonaws.us-east-1.bedrock-runtime",
    }
    for endpoint in endpoints:
        assert endpoint["PrivateDnsEnabled"] is True
        assert endpoint["SubnetIds"] == ["{PrivateSubnet}"]
        assert endpoint["SecurityGroupIds"] == ["{EndpointSecurityGroup}"]


def test_s3_is_reached_through_a_gateway_endpoint_on_the_private_route_table(resources):
    (endpoint,) = _endpoints(resources, "Gateway")

    assert endpoint["ServiceName"] == "com.amazonaws.us-east-1.s3"
    assert endpoint["RouteTableIds"] == ["{PrivateRouteTable}"]


def test_task_security_group_allows_nothing_in(resources):
    assert _ingress(resources, "TaskSecurityGroup") == set()


def test_task_security_group_allows_only_https_out_to_the_endpoints_and_s3(resources):
    assert _egress(resources, "TaskSecurityGroup") == {
        ("tcp", 443, 443, "{EndpointSecurityGroup}"),
        ("tcp", 443, 443, "pl-63a5400a"),
    }


def test_endpoint_security_group_allows_only_https_in_from_the_task(resources):
    assert _ingress(resources, "EndpointSecurityGroup") == {
        ("tcp", 443, 443, "{TaskSecurityGroup}"),
    }


def test_endpoint_security_group_allows_nothing_out(resources):
    # A group with no outbound rules gets AWS's allow-all rule, so the template replaces it
    # with one that matches no address: the loopback range never leaves a network interface.
    assert _egress(resources, "EndpointSecurityGroup") == {("-1", None, None, "127.0.0.1/32")}


# ---------- storage, registry and logs ----------
def test_bucket_is_private_and_encrypted(resources):
    bucket = _properties(resources, "Bucket")

    assert bucket["PublicAccessBlockConfiguration"] == {
        "BlockPublicAcls": True,
        "BlockPublicPolicy": True,
        "IgnorePublicAcls": True,
        "RestrictPublicBuckets": True,
    }
    (rule,) = bucket["BucketEncryption"]["ServerSideEncryptionConfiguration"]
    assert rule["ServerSideEncryptionByDefault"] == {"SSEAlgorithm": "AES256"}


def test_bucket_policy_denies_every_request_without_tls(resources):
    policy = _properties(resources, "BucketPolicy")
    (statement,) = policy["PolicyDocument"]["Statement"]

    assert policy["Bucket"] == "{Bucket}"
    assert statement == {
        "Sid": "DenyInsecureTransport",
        "Effect": "Deny",
        "Principal": "*",
        "Action": "s3:*",
        "Resource": ["{Bucket.Arn}", "{Bucket.Arn}/*"],
        "Condition": {"Bool": {"aws:SecureTransport": False}},
    }


def test_repository_scans_each_image_and_is_emptied_when_the_stack_is_deleted(resources):
    repository = _properties(resources, "Repository")

    assert repository["ImageScanningConfiguration"] == {"ScanOnPush": True}
    assert repository["EmptyOnDelete"] is True


def test_log_group_keeps_logs_for_seven_days(resources):
    assert _properties(resources, "LogGroup")["RetentionInDays"] == 7


# ---------- the task definition ----------
@pytest.fixture(scope="module")
def task_definition(resources):
    return _properties(resources, "TaskDefinition")


@pytest.fixture(scope="module")
def container(task_definition):
    (container,) = task_definition["ContainerDefinitions"]
    return container


def test_task_definition_runs_under_the_scoped_roles(task_definition):
    assert (task_definition["TaskRoleArn"], task_definition["ExecutionRoleArn"]) == (
        "{TaskRole.Arn}",
        "{ExecutionRole.Arn}",
    )


def test_task_definition_is_a_small_x86_64_fargate_task(task_definition):
    assert task_definition["RequiresCompatibilities"] == ["FARGATE"]
    assert task_definition["NetworkMode"] == "awsvpc"
    assert task_definition["RuntimePlatform"] == {
        "CpuArchitecture": "X86_64",
        "OperatingSystemFamily": "LINUX",
    }
    assert (task_definition["Cpu"], task_definition["Memory"]) == ("256", "512")


def test_container_runs_the_tagged_image_and_logs_to_its_group(container):
    assert container["Image"] == "{Repository.RepositoryUri}:abc1234"
    assert container["LogConfiguration"] == {
        "LogDriver": "awslogs",
        "Options": {
            "awslogs-group": "{LogGroup}",
            "awslogs-region": "us-east-1",
            "awslogs-stream-prefix": "agent",
        },
    }


def test_container_sets_the_models_region_and_output_cap_and_no_secrets(container):
    assert {variable["Name"]: variable["Value"] for variable in container["Environment"]} == {
        "AWS_DEFAULT_REGION": "us-east-1",
        "BEDROCK_MODEL_ID": PARAMETERS["BedrockModelId"],
        "FALLBACK_MODEL_ID": PARAMETERS["FallbackModelId"],
        "MAX_OUTPUT_TOKENS": PARAMETERS["MaxOutputTokens"],
    }
    assert "Secrets" not in container
