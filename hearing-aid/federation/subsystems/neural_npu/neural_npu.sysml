package NeuralNPUSubsystem {
    doc /* Opt-in SysML v2 / KerML subsystem refining the Capella Neural Accelerator (NPU) PA node (bd0d6f2c-eb8c-574b-86d2-76acbda569b8). */

    private import ScalarValues::*;
    private import ISQ::*;
    private import SI::*;

    item def AudioFrame;
    item def EnhancedCandidate;

    port def DnnInputPort {
        in item frame : AudioFrame;
    }

    port def DnnOutputPort {
        out item candidate : EnhancedCandidate;
    }

    part neuralAcceleratorCore {
        @seh::id { value = "ha-npu-core"; }
        // Manual engineering note: baseline quantized mask network targets 4.0 ms (1200 + 2300 + 500 us).

        port dnnFrameIn : DnnInputPort {
            @seh::id { value = "ha-npu-port-in"; }
        }

        port dnnCandidateOut : DnnOutputPort {
            @seh::id { value = "ha-npu-port-out"; }
        }

        action extractFeatures {
            @seh::id { value = "ha-npu-act-features"; }
            doc /* STFT and log-mel feature extraction on incoming AudioFrame. */
            attribute execution_time = 1200 [us];
        }

        action runQuantizedNet {
            @seh::id { value = "ha-npu-act-net"; }
            doc /* INT8 recurrent speech-mask inference kernel on NPU MAC array. */
            attribute execution_time = 2300 [us];
            attribute compute_load = 140 [MMAC/s];
            attribute resident_weights_sram = 256 [KiB];
            attribute active_scratch_sram = 128 [KiB];
        }

        action applyMaskPost {
            @seh::id { value = "ha-npu-act-post"; }
            doc /* Apply estimated speech mask and inverse STFT synthesis. */
            attribute execution_time = 500 [us];
        }
    }

    calc npuTotalLatency {
        return (neuralAcceleratorCore.extractFeatures.execution_time
            + neuralAcceleratorCore.runQuantizedNet.execution_time
            + neuralAcceleratorCore.applyMaskPost.execution_time) [ms];
    }

    assert constraint npuMemoryCap {
        neuralAcceleratorCore.runQuantizedNet.resident_weights_sram
            + neuralAcceleratorCore.runQuantizedNet.active_scratch_sram <= 512 [KiB]
    }

    // Advisory stage target (evaluates to passed at <= 6.0 ms, failed at 6.5 ms without blocking experimental workflow edits)
    constraint npuStageTarget {
        npuTotalLatency <= 6.0 [ms]
    }

    requirement <'NPU-TIME-01'> npuInferenceLatency {
        @seh::id { value = "ha-npu-req-time"; }
        doc /* Sequential NPU inference stages shall preserve end-to-end 10.0 ms DNN audio deadline (REQ-TIME-01). */
    }

    requirement <'NPU-RES-01'> npuMemoryAndCompute {
        @seh::id { value = "ha-npu-req-res"; }
        doc /* NPU resident weights plus active scratch SRAM and compute shall remain within usable reserve (REQ-RES-01). */
    }
}
