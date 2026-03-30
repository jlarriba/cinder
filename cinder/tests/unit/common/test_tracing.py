# Copyright 2024 OpenStack Foundation
# All Rights Reserved.
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

from unittest import mock

from cinder.common import tracing
from cinder.tests.unit import test


class TestTracingConfig(test.TestCase):
    def setUp(self):
        super(TestTracingConfig, self).setUp()
        tracing.register_opts(self.configuration)

    @property
    def configuration(self):
        from oslo_config import cfg
        return cfg.CONF

    def test_default_config_values(self):
        conf = self.configuration
        self.assertFalse(conf.tracing.enabled)
        self.assertEqual('http://localhost:4318', conf.tracing.otlp_endpoint)
        self.assertEqual('http/protobuf', conf.tracing.otlp_protocol)
        self.assertEqual('cinder-api', conf.tracing.service_name)
        self.assertEqual(1.0, conf.tracing.sampling_rate)
        self.assertFalse(conf.tracing.trace_sqlalchemy)
        self.assertTrue(conf.tracing.insecure)

    def test_tracing_opts_registered(self):
        self.assertIn('tracing', self.configuration)

    def test_otlp_protocol_choices(self):
        self.override_config('otlp_protocol', 'http/protobuf',
                             group='tracing')
        self.assertEqual('http/protobuf',
                         self.configuration.tracing.otlp_protocol)

        self.override_config('otlp_protocol', 'grpc', group='tracing')
        self.assertEqual('grpc', self.configuration.tracing.otlp_protocol)


class TestInitTracing(test.TestCase):
    def setUp(self):
        super(TestInitTracing, self).setUp()
        tracing.register_opts(tracing.CONF)
        tracing._TRACER_PROVIDER = None

    def tearDown(self):
        tracing._TRACER_PROVIDER = None
        super(TestInitTracing, self).tearDown()

    def test_init_tracing_disabled(self):
        self.override_config('enabled', False, group='tracing')
        tracing.init_tracing()
        self.assertIsNone(tracing._TRACER_PROVIDER)

    @mock.patch('cinder.common.tracing._instrument_sqlalchemy')
    @mock.patch('cinder.common.tracing._create_exporter')
    def test_init_tracing_enabled(self, mock_create_exporter,
                                  mock_instrument_sqla):
        mock_exporter = mock.MagicMock()
        mock_create_exporter.return_value = mock_exporter

        self.override_config('enabled', True, group='tracing')
        self.override_config('otlp_endpoint', 'http://tempo:4318',
                             group='tracing')
        self.override_config('service_name', 'test-cinder', group='tracing')
        self.override_config('sampling_rate', 0.5, group='tracing')

        tracing.init_tracing()

        self.assertIsNotNone(tracing._TRACER_PROVIDER)
        mock_create_exporter.assert_called_once()
        # SQLAlchemy instrumentation should not be called (disabled by default)
        mock_instrument_sqla.assert_not_called()

    @mock.patch('cinder.common.tracing._instrument_sqlalchemy')
    @mock.patch('cinder.common.tracing._create_exporter')
    def test_init_tracing_sampling_rate(
            self, mock_create_exporter, mock_instrument_sqla):
        mock_create_exporter.return_value = mock.MagicMock()

        self.override_config('enabled', True, group='tracing')
        self.override_config('sampling_rate', 0.25, group='tracing')

        tracing.init_tracing()

        self.assertIsNotNone(tracing._TRACER_PROVIDER)

    @mock.patch('cinder.common.tracing._instrument_sqlalchemy')
    @mock.patch('cinder.common.tracing._create_exporter')
    def test_init_tracing_sqlalchemy_enabled(self, mock_create_exporter,
                                             mock_instrument_sqla):
        mock_create_exporter.return_value = mock.MagicMock()

        self.override_config('enabled', True, group='tracing')
        self.override_config('trace_sqlalchemy', True, group='tracing')

        tracing.init_tracing()

        mock_instrument_sqla.assert_called_once()

    @mock.patch('cinder.common.tracing._create_exporter')
    def test_init_tracing_exporter_none_aborts(self, mock_create_exporter):
        mock_create_exporter.return_value = None

        self.override_config('enabled', True, group='tracing')

        tracing.init_tracing()

        # Should return early without setting provider
        self.assertIsNone(tracing._TRACER_PROVIDER)


class TestCreateExporter(test.TestCase):
    def setUp(self):
        super(TestCreateExporter, self).setUp()
        tracing.register_opts(tracing.CONF)

    @mock.patch('opentelemetry.exporter.otlp.proto.http.trace_exporter'
                '.OTLPSpanExporter')
    def test_create_http_exporter(self, mock_exporter_cls):
        self.override_config('enabled', True, group='tracing')
        self.override_config('otlp_protocol', 'http/protobuf',
                             group='tracing')
        self.override_config('otlp_endpoint', 'http://tempo:4318',
                             group='tracing')

        exporter = tracing._create_exporter()

        mock_exporter_cls.assert_called_once_with(
            endpoint='http://tempo:4318/v1/traces',
        )
        self.assertIsNotNone(exporter)

    @mock.patch('opentelemetry.exporter.otlp.proto.grpc.trace_exporter'
                '.OTLPSpanExporter')
    def test_create_grpc_exporter(self, mock_exporter_cls):
        self.override_config('enabled', True, group='tracing')
        self.override_config('otlp_protocol', 'grpc', group='tracing')
        self.override_config('otlp_endpoint', 'http://tempo:4317',
                             group='tracing')
        self.override_config('insecure', True, group='tracing')

        exporter = tracing._create_exporter()

        mock_exporter_cls.assert_called_once_with(
            endpoint='http://tempo:4317',
            insecure=True,
        )
        self.assertIsNotNone(exporter)


class TestShutdownTracing(test.TestCase):
    def setUp(self):
        super(TestShutdownTracing, self).setUp()
        tracing.register_opts(tracing.CONF)
        tracing._TRACER_PROVIDER = None

    def tearDown(self):
        tracing._TRACER_PROVIDER = None
        super(TestShutdownTracing, self).tearDown()

    def test_shutdown_when_not_initialized(self):
        tracing._TRACER_PROVIDER = None
        tracing.shutdown_tracing()
        self.assertIsNone(tracing._TRACER_PROVIDER)

    def test_shutdown_when_initialized(self):
        mock_provider = mock.MagicMock()
        tracing._TRACER_PROVIDER = mock_provider

        tracing.shutdown_tracing()

        mock_provider.shutdown.assert_called_once()
        self.assertIsNone(tracing._TRACER_PROVIDER)
